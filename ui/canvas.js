"use strict";

import { appLogo, inferUniqueAppIcons, libraryIconOptions, loadAppIconRegistry, renderIconSlotGrid, setAppPackages } from "/icons.js";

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
  nodeDensity: "detailed",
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
};

let dragMode = null; // "pan" | "nodes" | "wire" | "marquee"
let wireTemp = null;
let draggingInventory = null;
let snapTarget = null;
let quickSearchAnchor = null;
let quickDeviceNodeId = "";
let toastTimer = null;
let pollTimer = null;
let validationTimer = null;
let overlayElapsedTimer = null;
let stepperElapsedTimer = null;

const REVIEWER_PREF_KEY = "puma.canvas.reviewer.v1";

function getStoredReviewer() {
  try {
    return localStorage.getItem(REVIEWER_PREF_KEY) || "";
  } catch {
    return "";
  }
}

function setStoredReviewer(val) {
  try {
    const clean = String(val || "").trim();
    if (clean) localStorage.setItem(REVIEWER_PREF_KEY, clean);
  } catch { /* ignore storage errors */ }
}

function formatExecDuration(ms) {
  if (ms === null || ms === undefined || ms === "") return "";
  const num = Number(ms);
  if (!Number.isFinite(num) || num < 0) return "";
  const totalSec = Math.round(num / 1000);
  if (totalSec < 60) return `${totalSec}s`;
  const m = Math.floor(totalSec / 60);
  const s = totalSec % 60;
  return `${m}m ${String(s).padStart(2, "0")}s`;
}

function formatTimingOrNotRecorded(ms) {
  if (ms === null || ms === undefined || ms === "") return "Not recorded";
  const num = Number(ms);
  if (!Number.isFinite(num) || num < 0) return "Not recorded";
  if (num < 1000) return `${Math.round(num)}ms`;
  return `${(num / 1000).toFixed(2)}s (${Math.round(num)}ms)`;
}

function safeCaptureUrl(url) {
  const s = String(url || "").trim();
  return /^\/api\/capture\/[\w-]+\/\d+(?:\?download=1)?$/.test(s) ? s : "";
}

function captureDownloadUrl(url, explicitDl = "") {
  const dl = safeCaptureUrl(explicitDl);
  if (dl) return dl;
  const base = safeCaptureUrl(url);
  if (!base) return "";
  return base.includes("?download=1") ? base : `${base}?download=1`;
}

function scenarioDirtyFingerprint(scn = state.scenario) {
  const s = scn || {};
  return JSON.stringify({
    name: String(s.name || "Untitled scenario").trim() || "Untitled scenario",
    seed: Number(s.seed ?? 42),
    defaults: s.defaults || {},
    nodes: (s.nodes || []).map((n) => ({
      id: n.id, kind: n.kind, app_id: n.app_id, action_id: n.action_id,
      label: n.label, device_id: n.device_id, target_device_id: n.target_device_id,
      x: n.x, y: n.y, inputs: n.inputs, session_inputs: n.session_inputs,
      overrides: n.overrides, timing: n.timing, preconditions: n.preconditions,
      assertions: n.assertions, retry: n.retry, repeat: n.repeat,
      on_failure: n.on_failure, ground_truth: n.ground_truth,
      advanced: n.advanced, control: n.control, blueprint: n.blueprint,
    })),
    edges: (s.edges || []).map((e) => ({ id: e.id, from: e.from, to: e.to, condition: e.condition || "always" })),
    groups: (s.groups || []).map((g) => ({ id: g.id, name: g.name, node_ids: g.node_ids })),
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
  const baseTitle = "PUMA Canvas";
  document.title = dirty ? `• ${baseTitle}` : baseTitle;
}

function markScenarioClean() {
  state.cleanScenarioSnapshot = scenarioDirtyFingerprint(state.scenario);
  syncDirtyIndicator();
}

function isScenarioDirty() {
  if (!state.scenario.id && !(state.scenario.nodes || []).length &&
      (String(state.scenario.name || "Untitled scenario").trim() || "Untitled scenario") === "Untitled scenario") {
    return false;
  }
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
    dlg.close();
    void onProceed();
  };
  $("#unsaved-save-btn").onclick = async () => {
    const errEl = $("#unsaved-error");
    if (errEl) { errEl.textContent = ""; errEl.hidden = true; }
    try {
      const saved = await saveCurrentScenario();
      if (!saved) {
        if (errEl) {
          errEl.textContent = "Could not save because of a revision conflict. Reload before overwriting.";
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

function safeArtifactDownloadUrl(url) {
  return typeof url === "string" && /^\/api\/runs\/[A-Za-z0-9_-]+\/artifacts\/\d+\/download$/.test(url) ? url : "";
}

function resetToBlankScenario() {
  snapshotHistory();
  state.scenario = {
    id: "", name: "Untitled scenario", seed: 42, revision: 0,
    defaults: {
      timeout_s: 120, delay_before_ms: 0, max_attempts: 1, backoff_ms: 500,
      on_failure: "stop", capture_screenshot: true, record_gtl: true,
      require_app_version: true, writes_authorized: false,
    },
    nodes: [], edges: [], groups: [], metadata: { generation: 0, parent_ids: [] },
  };
  state.selectedNodes.clear();
  state.selectedEdgeId = "";
  clearInterval(pollTimer);
  pollTimer = null;
  state.activeRun = null;
  state.activeRunId = "";
  state.lastRunId = "";
  state.bpActiveRep = {};
  state.activeTest = null;
  state.lastValidation = null;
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
  renderInventory();
  renderCanvas();
}

function scheduleValidation(delay = 160) {
  clearTimeout(validationTimer);
  validationTimer = setTimeout(() => {
    void validateCurrentScenario(true);
  }, delay);
}

function esc(val) {
  return String(val ?? "").replace(/[&<>"']/g, (ch) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[ch]
  );
}

function playSound(category, event) {
  try {
    return Boolean(window.PumaSound?.play(category, event));
  } catch {
    return false;
  }
}

function toast(msg, error = false) {
  const el = $("#toast");
  el.textContent = msg;
  el.classList.toggle("ic-toast-error", error);
  el.hidden = false;
  if (error) playSound("alerts", "error");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.hidden = true; }, error ? 7000 : 3200);
}

async function api(route, data) {
  const opts = data === undefined ? {} : {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-PUMA-Token": state.config?.token || "" },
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
  return body;
}

function formatShortTimestamp(iso) {
  if (!iso) return "";
  const ms = Date.parse(iso);
  if (!Number.isFinite(ms)) return String(iso);
  const diffMin = Math.round((Date.now() - ms) / 60000);
  if (diffMin >= 0 && diffMin < 1) return "just now";
  if (diffMin > 0 && diffMin < 60) return `${diffMin}m ago`;
  const diffHr = Math.round(diffMin / 60);
  if (diffHr > 0 && diffHr < 24) return `${diffHr}h ago`;
  return new Date(ms).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
}

function snapshotHistory() {
  state.undoStack.push(JSON.stringify({
    name: state.scenario.name,
    seed: state.scenario.seed,
    nodes: state.scenario.nodes,
    edges: state.scenario.edges,
    groups: state.scenario.groups,
  }));
  if (state.undoStack.length > 60) state.undoStack.shift();
  state.redoStack = [];
}

function restoreSnapshot(rawJson) {
  const snap = JSON.parse(rawJson);
  Object.assign(state.scenario, snap);
  state.selectedNodes.clear();
  state.selectedEdgeId = "";
  renderCanvas();
  scheduleValidation(40);
  void refreshNextCompat();
}

function isMatchingRunOverlayActive() {
  return Boolean(state.activeRun && !isRunHistoricalAgainstCanvas(state.activeRun));
}

function guardMatchingRunOverlayEdit(actionName = "edit the scenario") {
  if (!isMatchingRunOverlayActive()) return false;
  toast(`Viewing execution results — click 'Edit canvas' to ${actionName}.`);
  return true;
}

function undo() {
  if (guardMatchingRunOverlayEdit("undo changes")) return;
  if (!state.undoStack.length) return;
  state.redoStack.push(JSON.stringify({
    name: state.scenario.name, seed: state.scenario.seed,
    nodes: state.scenario.nodes, edges: state.scenario.edges, groups: state.scenario.groups,
  }));
  restoreSnapshot(state.undoStack.pop());
}

function redo() {
  if (guardMatchingRunOverlayEdit("redo changes")) return;
  if (!state.redoStack.length) return;
  state.undoStack.push(JSON.stringify({
    name: state.scenario.name, seed: state.scenario.seed,
    nodes: state.scenario.nodes, edges: state.scenario.edges, groups: state.scenario.groups,
  }));
  restoreSnapshot(state.redoStack.pop());
}

function screenToCanvas(clientX, clientY) {
  const rect = $("#canvas-viewport").getBoundingClientRect();
  return {
    x: (clientX - rect.left - state.panX) / state.zoom,
    y: (clientY - rect.top - state.panY) / state.zoom,
  };
}

function deviceById(id) {
  return state.devices.find((d) => d.id === id) || null;
}

function appPlatformOf(app) {
  return app?.platform === "ios" ? "ios" : "android";
}

function inventoryAppName(app) {
  return String(app?.name || "").replace(/\s+\((?:Android|iOS)\)$/i, "");
}

function actionOrigin(app, action) {
  return action.integration_class ?? app.integration_class;
}

function matchesOrigin(app) {
  const origin = state.originFilter;
  return origin === "all" || app.integration_class === origin ||
    app.actions.some((action) => actionOrigin(app, action) === origin);
}

function originBadge(integrationClass) {
  if (!["Native", "Custom"].includes(integrationClass)) return "";
  const description = integrationClass === "Native" ? "Official NFI PUMA integration" : "Custom workspace integration";
  return `<span class="ic-origin-tag" title="${description}">${integrationClass}</span>`;
}

const INVENTORY_PREF_KEY = "puma.canvas.inventory.v1";

function connectedDevicePlatform(devices) {
  const plats = [...new Set((devices || [])
    .filter((d) => d.state === "device")
    .map((d) => (d.platform === "ios" ? "ios" : "android")))];
  return plats.length === 1 ? plats[0] : "all";
}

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
  return plat !== "ios" && state.apps.firefox ? "firefox" : "";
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
      `<option value="${esc(m.id)}">${esc(m.alias)} (matched · ${esc(m.model || m.serial || m.id)})</option>`
    );
    const others = (state.devices || []).filter((d) => !matchedIds.has(d.id)).map((d) =>
      `<option value="${esc(d.id)}">${esc(d.alias)} (${esc(d.model || d.serial || d.id)})</option>`
    );
    return matched.concat(others).join("") || `<option value="">No existing profiles</option>`;
  };
  return `<div><strong>Identity reconciliation needed (${recs.length})</strong> — confirm whether this discovered handset matches an existing profile or is a new device.</div>` +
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
  const active =
    deviceById(state.defaultDeviceId) ||
    state.devices.find((d) => d.state === "device") ||
    state.devices[0] ||
    null;
  if (active && !state.defaultDeviceId) state.defaultDeviceId = active.id;
  const onlineCount = state.devices.filter((d) => d.state === "device").length;
  const pendingRecs = state.pendingReconciliations || [];
  const activeOnline = active ? active.state === "device" : false;
  $("#active-device-dot").style.backgroundColor = pendingRecs.length ? "#d97706" : (!active ? "#94a3b8" : (activeOnline ? active.color : "#f59e0b"));
  $("#active-device-label").textContent = !active ? "No phone" : (activeOnline ? active.alias : `${active.alias} (offline)`);
  $("#device-pill").title = active
    ? `${active.alias} · ${activeOnline ? "online" : (active.state || "offline")} (${onlineCount} online in workspace)`
    : "No phones discovered";
  $("#device-count-badge").textContent = pendingRecs.length
    ? `${onlineCount} online · ${pendingRecs.length} ambiguity`
    : `${onlineCount} online`;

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
  if (!state.devices.length) {
    listEl.innerHTML = `<div class="ic-muted" style="padding:8px;">No devices registered. Click <strong>Discover devices</strong> or register an offline handset below.</div>`;
    return;
  }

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
            ? `<span class="ic-dev-badge ic-dev-badge-online">Connected · ${esc(d.transport || "USB")}</span>`
            : `<span class="ic-dev-badge ic-dev-badge-offline">Offline${d.last_seen ? ` · Last seen ${esc(formatShortTimestamp(d.last_seen))}` : ""} · unavailable for execution</span>`;
    const persona = personaForDevice(d);
    const personaBadge = persona
      ? `<span class="ic-dev-badge ic-dev-badge-persona">Persona: ${esc(persona.name)}</span>`
      : `<span class="ic-dev-badge">No persona</span>`;
    const comp = d.profile_completeness || (d.profile_configured ? "ready" : "unconfigured");
    const compLabel = d.profile_completeness_label || (comp === "ready" ? "Profile ready" : comp === "basic" ? "Basic profile" : "Unconfigured");
    const cfgCls = comp === "ready" ? "ic-dev-badge-ok" : comp === "basic" ? "" : "ic-dev-badge-warn";
    const cfgBadge = `<span class="ic-dev-badge ${cfgCls}">${esc(compLabel)}</span>`;
    const isActive = d.id === state.defaultDeviceId;

    return `<div class="ic-dev-row${isActive ? " ic-dev-row-active" : ""}${!isOnline ? " ic-dev-row-offline" : ""}">` +
      `<button type="button" class="ic-dev-row-select" data-pick-device="${esc(d.id)}" title="Set ${esc(d.alias)} as default device">` +
        `<div class="ic-dev-row-top">` +
          `<span class="ic-dot" style="background-color:${esc(d.color || "#94a3b8")}"></span>` +
          `<span class="ic-dev-row-name">${esc(d.alias || d.model || d.id)}</span>` +
          (isActive ? `<span class="ic-muted">(active)</span>` : "") +
        `</div>` +
        `<div class="ic-dev-row-sub"><span>${esc(hwLine)}</span><span>·</span><span>${esc(platStr)}</span>${d.serial ? `<span>· <code>${esc(d.serial)}</code></span>` : ""}</div>` +
        `<div class="ic-dev-row-badges">${connBadge}${personaBadge}${cfgBadge}</div>` +
      `</button>` +
      `<div class="ic-dev-row-actions">` +
        `<button type="button" class="ic-btn-xs" data-configure-device="${esc(d.id)}">Configure</button>` +
      `</div>` +
    `</div>`;
  }).join("");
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
      footNote.textContent = "Viewing historical lifecycle epoch · Accounts & recipients save immediately";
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
  shell.innerHTML = `<div class="ic-dev-modal-head"><div class="ic-dev-head-copy"><h2 id="dev-modal-title">Loading device profile…</h2></div><button type="button" class="ic-dialog-x" data-dev-close aria-label="Close">×</button></div><div class="ic-dev-panel"><p class="ic-muted">Fetching authoritative device workspace…</p></div>`;
  if (!dlg.open) dlg.showModal();
  await reloadDeviceModalWorkspace({ preserveDirty: false });
}

async function openPersonasManagerModal(returnDeviceId = "", startCreate = false) {
  closePopovers();
  if ($("#aux-dialog")?.open) $("#aux-dialog").close();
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

async function reloadDeviceModalWorkspace({ preserveDirty = true } = {}) {
  if (!devModal.deviceId) return;
  const savedDraft = (preserveDirty && devModal.dirty && devModal.draftOverview && devModal.draftDefaults && devModal.workspace?.device?.id === devModal.deviceId)
    ? {
        overview: { ...devModal.draftOverview },
        defaults: {
          ...devModal.draftDefaults,
          interruption_policy: { ...(devModal.draftDefaults.interruption_policy || {}) },
        },
        defaultsTouched: Boolean(devModal.defaultsTouched),
      }
    : null;
  try {
    const q = devModal.epochId ? `?epoch_id=${encodeURIComponent(devModal.epochId)}` : "";
    const [ws, personas] = await Promise.all([
      api(`devices/${encodeURIComponent(devModal.deviceId)}${q}`),
      api("personas").catch(() => null),
    ]);
    devModal.workspace = ws;
    devModal.personas = Array.isArray(personas) ? personas : (ws.personas || []);
    state.personas = devModal.personas;
    seedDevModalDrafts(ws);
    if (savedDraft) {
      devModal.draftOverview = savedDraft.overview;
      devModal.draftDefaults = savedDraft.defaults;
      devModal.defaultsTouched = savedDraft.defaultsTouched;
    }
    renderDeviceConfigModal();
    if (savedDraft) recomputeDevModalDirty();
  } catch (err) {
    toast(err.message, true);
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

function renderDeviceConfigModal() {
  const shell = $("#dev-modal-shell");
  if (!shell) return;

  if (devModal.mode === "personas") {
    renderPersonasModalContent(shell);
    return;
  }

  const ws = devModal.workspace;
  if (!ws) return;
  const dev = ws.device || {};
  const obs = ws.overview?.observed || {};
  const ov = devModal.draftOverview || {};
  const df = devModal.draftDefaults || {};
  const defSources = ws.defaults?.sources || {};
  const isOnline = dev.state === "device";
  const platKey = dev.platform === "ios" ? "platform.ios" : "platform.android";
  const platLabel = dev.platform === "ios"
    ? `iOS ${obs.os_version || ""}`.trim()
    : (obs.os_version ? `Android ${obs.os_version}` : "Android");
  const mfgLine = [obs.manufacturer || dev.manufacturer || "Handset", platLabel].filter(Boolean).join(" · ");
  const connPill = isOnline
    ? `<span class="ic-dev-badge ic-dev-badge-online">Connected · ${esc(obs.transport || dev.transport || "ADB")}</span>`
    : `<span class="ic-dev-badge ic-dev-badge-offline">Offline · unavailable for execution</span>`;

  const discardAlert = devModal.confirmDiscard
    ? `<div class="ic-dev-inline-alert ic-dev-inline-alert-warn" role="alert">` +
        `<span><strong>Unsaved profile edits.</strong> Save your changes before ${devModal.pendingAction ? "continuing" : "closing"} or discard them?</span>` +
        `<div style="display:flex;gap:6px;flex-wrap:wrap;">` +
          `<button type="button" class="ic-btn-xs" data-dev-keep-editing>Keep editing</button>` +
          `<button type="button" class="ic-btn-xs ic-pill-danger" data-dev-discard-close>Discard changes</button>` +
          `<button type="button" class="ic-btn-xs ic-btn-primary-xs" data-dev-save-close>${devModal.pendingAction ? "Save &amp; continue" : "Save &amp; close"}</button>` +
        `</div>` +
      `</div>`
    : "";

  const deleteConfirmAlert = devModal.pendingDelete && ["account", "recipient"].includes(devModal.pendingDelete.kind)
    ? `<div id="dev-delete-confirm-bar" class="ic-dev-inline-alert ic-dev-inline-alert-warn" role="alert">` +
        `<span><strong>Delete ${devModal.pendingDelete.kind} '${esc(devModal.pendingDelete.label)}'?</strong> Future scenarios will no longer inherit or select it; historical execution records and captured evidence remain intact.</span>` +
        `<div style="display:flex;gap:6px;flex-wrap:wrap;">` +
          `<button type="button" class="ic-btn-xs" data-dev-del-cancel>Cancel</button>` +
          `<button type="button" class="ic-btn-xs ic-pill-danger" data-dev-del-confirm>Confirm delete</button>` +
        `</div>` +
      `</div>`
    : "";

  const conflictAlert = devModal.conflictError
    ? `<div class="ic-dev-inline-alert ic-dev-inline-alert-err" role="alert">` +
        `<span><strong>Profile update conflict (409):</strong> ${esc(devModal.conflictError)}</span>` +
        `<button type="button" class="ic-btn-xs ic-btn-primary-xs" data-dev-reload-latest>Reload latest profile</button>` +
      `</div>`
    : "";

  const recAlert = (ws.pending_reconciliations || []).length
    ? `<div class="ic-reconcile-banner" style="margin:10px 18px 0;">${renderReconcileBannerHtml(ws.pending_reconciliations, "modal")}</div>`
    : "";

  const tabs = [
    { id: "overview", label: "Overview", count: "" },
    { id: "accounts", label: "Accounts", count: String((ws.accounts || []).length) },
    { id: "applications", label: "Applications", count: String((ws.applications || []).filter((a) => !a.is_system_package).length) },
    { id: "recipients", label: "Recipients", count: String((ws.recipients || []).length) },
    { id: "defaults", label: "Defaults", count: "" },
    { id: "history", label: "History", count: String((ws.history?.items || []).length) },
  ];

  const railHtml = tabs.map((t) =>
    `<button type="button" class="ic-dev-tab-btn" role="tab" aria-selected="${t.id === devModal.tab}" data-dev-tab="${t.id}">` +
      `<span>${esc(t.label)}</span>` +
      (t.count !== "" ? `<span class="ic-dev-tab-cnt">${esc(t.count)}</span>` : "") +
    `</button>`
  ).join("");

  let panelHtml = "";
  if (devModal.tab === "overview") {
    const personaOpts = `<option value="">No assigned persona</option>` +
      (devModal.personas || []).map((p) =>
        `<option value="${esc(p.id)}"${p.id === ov.persona_id ? " selected" : ""}>${esc(p.name)}</option>`
      ).join("");
    panelHtml = `
      <div class="ic-dev-section-card">
        <div class="ic-dev-section-head">
          <h3>Practitioner-defined profile</h3>
          <span class="ic-dev-badge">Editable</span>
        </div>
        <div class="ic-field-row">
          <div class="ic-field">
            <label for="dev-ov-alias">Friendly name *</label>
            <input id="dev-ov-alias" data-ov-field="alias" type="text" maxlength="80" value="${esc(ov.alias)}">
          </div>
          <div class="ic-field">
            <label for="dev-ov-purpose">Purpose / role</label>
            <input id="dev-ov-purpose" data-ov-field="purpose" type="text" maxlength="160" placeholder="e.g. Sender handset, Acquisition control" value="${esc(ov.purpose)}">
          </div>
        </div>
        <div class="ic-field-row">
          <div class="ic-field">
            <label for="dev-ov-persona">Assigned test persona</label>
            <div style="display:flex;gap:6px;align-items:center;">
              <select id="dev-ov-persona" data-ov-field="persona_id" style="flex:1;min-width:0;">${personaOpts}</select>
              <button type="button" class="ic-btn-xs" data-open-personas="new">+ New persona</button>
            </div>
          </div>
          <div class="ic-field">
            <label for="dev-ov-category">Category</label>
            <input id="dev-ov-category" data-ov-field="category" type="text" maxlength="80" placeholder="Research phone" value="${esc(ov.category)}">
          </div>
        </div>
        <div class="ic-field-row">
          <div class="ic-field">
            <label for="dev-ov-custodian">Custodian</label>
            <input id="dev-ov-custodian" data-ov-field="custodian" type="text" maxlength="160" value="${esc(ov.custodian)}">
          </div>
          <div class="ic-field">
            <label for="dev-ov-location">Bench location</label>
            <input id="dev-ov-location" data-ov-field="location" type="text" maxlength="160" value="${esc(ov.location)}">
          </div>
        </div>
        <div class="ic-field">
          <label for="dev-ov-notes">Operational notes</label>
          <textarea id="dev-ov-notes" data-ov-field="notes" rows="2" maxlength="1200" placeholder="Non-secret bench setup notes...">${esc(ov.notes)}</textarea>
        </div>
      </div>

      <div class="ic-dev-section-card ic-dev-readonly-card">
        <div class="ic-dev-section-head">
          <h3>Discovered hardware information</h3>
          <span class="ic-dev-badge">Read-only · ADB observed</span>
        </div>
        <div class="ic-dev-kv-grid">
          <div class="ic-dev-kv"><span class="ic-dev-kv-lbl">Manufacturer</span><span class="ic-dev-kv-val">${esc(obs.manufacturer || "—")}</span></div>
          <div class="ic-dev-kv"><span class="ic-dev-kv-lbl">Model</span><span class="ic-dev-kv-val">${esc(obs.model || "—")}</span></div>
          <div class="ic-dev-kv"><span class="ic-dev-kv-lbl">OS version</span><span class="ic-dev-kv-val">${esc(platLabel || "—")}</span></div>
          <div class="ic-dev-kv"><span class="ic-dev-kv-lbl">Build</span><span class="ic-dev-kv-val"><code>${esc(obs.os_build || "—")}</code></span></div>
          <div class="ic-dev-kv"><span class="ic-dev-kv-lbl">Connection</span><span class="ic-dev-kv-val">${esc(obs.connection_state || "unknown")}${obs.transport ? ` · ${esc(obs.transport)}` : ""}</span></div>
          <div class="ic-dev-kv"><span class="ic-dev-kv-lbl">Hardware / ADB serial</span><span class="ic-dev-kv-val"><code>${esc(obs.serial || obs.hardware_id || "—")}</code></span></div>
          <div class="ic-dev-kv"><span class="ic-dev-kv-lbl">Last observed</span><span class="ic-dev-kv-val">${esc(obs.last_seen ? new Date(obs.last_seen).toLocaleString() : "Never observed")}</span></div>
          <div class="ic-dev-kv"><span class="ic-dev-kv-lbl">Profile identity</span><span class="ic-dev-kv-val"><code>${esc(dev.id)}</code> · epoch <code>${esc(ws.selected_epoch_id || ws.active_epoch_id || "—")}</code></span></div>
        </div>
      </div>`;
  } else if (devModal.tab === "accounts") {
    const accounts = ws.accounts || [];
    const devPlat = (dev.platform || "android").toLowerCase();
    const editingAcct = devModal.editingAccountId ? accounts.find((a) => a.id === devModal.editingAccountId) : null;
    const showAcctForm = Boolean(editingAcct || devModal.showAddAccountForm);
    const pkgOptions = [];
    const seenPkg = new Set();
    for (const aid of state.appIds) {
      const a = state.apps[aid];
      if (a?.platform && a.platform.toLowerCase() !== devPlat) continue;
      if (a?.package && !seenPkg.has(a.package)) {
        seenPkg.add(a.package);
        pkgOptions.push({ pkg: a.package, name: inventoryAppName(a) });
      }
    }
    for (const inst of ws.applications || []) {
      if (inst.package && !inst.is_system_package && !seenPkg.has(inst.package)) {
        seenPkg.add(inst.package);
        pkgOptions.push({ pkg: inst.package, name: inst.friendly_name || inst.app_name || inst.package });
      }
    }
    if (editingAcct?.app_package && !seenPkg.has(editingAcct.app_package)) {
      seenPkg.add(editingAcct.app_package);
      pkgOptions.push({ pkg: editingAcct.app_package, name: appFriendlyNameByPackage(editingAcct.app_package) || editingAcct.app_package });
    }
    const acctRows = accounts.length
      ? accounts.map((a) => {
          const aid = appIdByPackage(a.app_package);
          const appName = a.scope === "primary_device"
            ? "Primary device account"
            : (appFriendlyNameByPackage(a.app_package) || a.app_package || "App account");
          const logoHtml = aid ? appLogo(aid, 24, appName) : appLogo(a.app_package || appName, 24, appName);
          const identityLine = a.login_identifier || a.app_package || a.scope;
          const loginNote = a.login_confirmed
            ? `Confirmed identity${a.last_confirmed_at ? ` · ${formatShortTimestamp(a.last_confirmed_at)}` : ""}`
            : "Configured identity · Active login not confirmed";
          return `<div class="ic-dev-item-row">` +
            `<div class="ic-dev-item-main">` +
              logoHtml +
              `<div style="min-width:0;">` +
                `<div><strong>${esc(appName)}${a.display_name ? ` — ${esc(a.display_name)}` : ""}</strong></div>` +
                `<div class="ic-muted">${esc(identityLine)}</div>` +
                `<div class="ic-muted" style="font-size:11px;margin-top:2px;">${esc(loginNote)}</div>` +
              `</div>` +
            `</div>` +
            `<div class="ic-dev-item-actions">` +
              (!a.login_confirmed ? `<button type="button" class="ic-btn-xs" data-acct-confirm="${esc(a.id)}" title="Mark that you manually verified this account is logged in on the handset">Confirm login</button>` : "") +
              `<button type="button" class="ic-btn-xs" data-acct-edit="${esc(a.id)}" aria-label="Edit account ${esc(a.display_name || identityLine)}" title="Edit account">✎ Edit</button>` +
              `<button type="button" class="ic-btn-xs ic-pill-danger" data-acct-delete="${esc(a.id)}" aria-label="Delete account ${esc(a.display_name || identityLine)}">Delete</button>` +
            `</div>` +
          `</div>`;
        }).join("")
      : `<p class="ic-muted">No test accounts configured for this device epoch yet.</p>`;

    const editPkg = editingAcct?.app_package || "";
    const pkgSelectOpts = `<option value="">Select application package…</option>` +
      pkgOptions.map((o) => `<option value="${esc(o.pkg)}"${o.pkg === editPkg ? " selected" : ""}>${esc(o.name)} (${esc(o.pkg)})</option>`).join("");

    const acctFormHtml = showAcctForm ? `
      <form id="dev-acct-form" class="ic-dev-section-card">
        <div class="ic-dev-section-head">
          <h3>${editingAcct ? "Edit test account" : "Add test account"}</h3>
          <button type="button" class="ic-btn-xs" data-acct-cancel-edit>Cancel</button>
        </div>
        <input type="hidden" name="acct_id" value="${esc(editingAcct?.id || "")}">
        <input type="hidden" name="acct_ver" value="${esc(editingAcct?.version ?? "")}">
        <div class="ic-field-row">
          <div class="ic-field">
            <label for="acct-pkg-sel">Application package *</label>
            <select id="acct-pkg-sel" name="app_package">${pkgSelectOpts}</select>
          </div>
          <div class="ic-field">
            <label for="acct-scope">Account scope</label>
            <select id="acct-scope" name="scope">
              <option value="app_account"${(editingAcct?.scope || "app_account") === "app_account" ? " selected" : ""}>Application account</option>
              <option value="primary_device"${editingAcct?.scope === "primary_device" ? " selected" : ""}>Primary device account</option>
              <option value="secondary_device"${editingAcct?.scope === "secondary_device" ? " selected" : ""}>Secondary device account</option>
            </select>
          </div>
        </div>
        <div class="ic-field-row">
          <div class="ic-field">
            <label for="acct-disp">Display name *</label>
            <input id="acct-disp" name="display_name" type="text" maxlength="160" placeholder="e.g. Alice" value="${esc(editingAcct?.display_name || "")}">
          </div>
          <div class="ic-field">
            <label for="acct-ident">Login identifier / handle *</label>
            <input id="acct-ident" name="login_identifier" type="text" maxlength="160" placeholder="e.g. +31600000001 or @test_alice" value="${esc(editingAcct?.login_identifier || "")}">
          </div>
        </div>
        <div class="ic-dialog-actions" style="margin-top:4px;">
          <button type="submit" class="ic-pill ic-pill-run">${editingAcct ? "Update account" : "Save account"}</button>
        </div>
      </form>` : "";

    panelHtml = `
      <div class="ic-dev-section-card">
        <div class="ic-dev-section-head">
          <div>
            <h3>Accounts (${accounts.length})</h3>
            <div class="ic-muted" style="font-size:11.5px;">Test identities configured for this handset</div>
          </div>
          ${!showAcctForm ? `<button type="button" id="dev-add-acct-toggle-btn" class="ic-pill" data-acct-show-form>+ Add account</button>` : ""}
        </div>
        ${acctRows}
      </div>
      ${acctFormHtml}
      <div class="ic-dev-notice" style="margin-bottom:0;">
        Accounts describe test identities. Sign in separately on the handset. Passwords, OTPs and authentication tokens are not stored.
      </div>`;
  } else if (devModal.tab === "applications") {
    const allApps = ws.applications || [];
    const userAppsCount = allApps.filter((a) => !a.is_system_package).length;
    const sysCount = allApps.filter((a) => a.is_system_package === true).length;
    const q = (devModal.appSearch || "").trim().toLowerCase();
    const filtered = allApps.filter((a) => {
      if (!devModal.showSystemPackages && a.is_system_package === true) return false;
      if (devModal.appFilter === "integrated" && !a.puma_available) return false;
      if (devModal.appFilter === "drift" && a.compatibility_status !== "version_drift") return false;
      if (devModal.appFilter === "unintegrated" && a.puma_available) return false;
      if (q) {
        const hay = `${a.friendly_name || ""} ${a.app_name || ""} ${a.package || ""}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
    const sysHiddenCount = !devModal.showSystemPackages ? sysCount : 0;

    const appRows = filtered.length
      ? `<div class="ic-app-settings-list">` + filtered.map((a) => {
          const dispName = a.friendly_name || (a.app_name && a.app_name !== a.package ? a.app_name : "") || a.package;
          const verTxt = a.version_name ? `Version ${a.version_name}` : "Version unknown";
          const rightTxt = a.compatibility_status === "version_drift"
            ? `Version drift${a.supported_version ? ` (pinned ${a.supported_version})` : ""}`
            : a.puma_available
              ? (a.origin === "Custom" ? "Custom integration" : "Integrated")
              : "Unintegrated";
          const rightCls = a.compatibility_status === "version_drift"
            ? "is-drift"
            : a.puma_available
              ? "is-integrated"
              : "is-unintegrated";
          const logoHtml = appLogo(a.puma_app_id || a.package, 28, dispName);
          return `<div class="ic-app-settings-row">` +
            `<div class="ic-app-settings-main">` +
              logoHtml +
              `<div class="ic-app-settings-copy">` +
                `<div class="ic-app-settings-title">${esc(dispName)}${a.is_system_package ? ` <span class="ic-muted" style="font-weight:400;">(System)</span>` : ""}</div>` +
                `<div class="ic-app-settings-pkg"><code>${esc(a.package)}</code></div>` +
                `<div class="ic-app-settings-ver">${esc(verTxt)}${a.verified_physical ? " · Physically verified" : ""}</div>` +
              `</div>` +
            `</div>` +
            `<div class="ic-app-settings-right ${rightCls}">${esc(rightTxt)}</div>` +
          `</div>`;
        }).join("") + `</div>`
      : `<p class="ic-muted">No matching applications${sysHiddenCount ? ` (${sysHiddenCount} system packages hidden)` : ""}.</p>`;

    panelHtml = `
      <div class="ic-dev-section-head" style="margin-bottom:8px;">
        <h3>Applications</h3>
        <span class="ic-muted" style="font-size:12px;">${userAppsCount} user application${userAppsCount === 1 ? "" : "s"}</span>
      </div>
      <div class="ic-field" style="margin-bottom:8px;">
        <input id="dev-app-search" type="search" value="${esc(devModal.appSearch)}" placeholder="Search applications..." aria-label="Search device applications">
      </div>
      <div class="ic-dev-filter-bar">
        <div class="ic-dev-filter-pills" role="group" aria-label="Filter applications">
          ${[["all", "All"], ["integrated", "Integrated"], ["drift", "Version drift"], ["unintegrated", "Unintegrated"]].map(([k, lbl]) =>
            `<button type="button" class="ic-chip${devModal.appFilter === k ? " ic-chip-active" : ""}" data-app-filter="${k}">${lbl}</button>`
          ).join("")}
        </div>
      </div>
      <div>${appRows}</div>
      <label class="ic-field-inline" style="margin-top:10px;">
        <input type="checkbox" id="dev-show-sys-pkgs"${devModal.showSystemPackages ? " checked" : ""}>
        <span>Show system packages (${sysCount})</span>
      </label>`;
  } else if (devModal.tab === "recipients") {
    const recips = ws.recipients || [];
    const accounts = ws.accounts || [];
    const devPlat = (dev.platform || "android").toLowerCase();
    const appPkgs = new Map();
    const msgApps = [];
    for (const aid of state.appIds) {
      const a = state.apps[aid];
      if (!a?.package || a.package === "com.android.vending") continue;
      if (a.platform && a.platform.toLowerCase() !== devPlat) continue;
      const hasRecip = a.actions?.some((act) =>
        act.requires_recipient || (act.fields || []).some((fld) => RECIPIENT_FIELDS.has(fld.name))
      );
      if (a.requires_account || hasRecip) {
        msgApps.push(a);
      }
    }
    const labelCounts = {};
    for (const a of msgApps) {
      const base = inventoryAppName(a);
      labelCounts[base] = (labelCounts[base] || 0) + 1;
    }
    for (const a of msgApps) {
      const base = inventoryAppName(a);
      const disp = labelCounts[base] > 1 && a.platform ? `${base} (${a.platform === "ios" ? "iOS" : "Android"})` : base;
      appPkgs.set(a.package, disp);
    }
    for (const r of recips) {
      if (r.app_package && !appPkgs.has(r.app_package)) {
        appPkgs.set(r.app_package, r.app_name || appFriendlyNameByPackage(r.app_package) || r.app_package);
      }
    }
    const rq = (devModal.recipSearch || "").trim().toLowerCase();
    const filteredRecips = recips.filter((r) => {
      if (devModal.recipAppFilter !== "all" && r.app_package !== devModal.recipAppFilter) return false;
      if (rq) {
        const hay = `${r.exact_display_name || ""} ${r.target_identifier || ""} ${r.app_name || ""} ${r.target_persona_name || ""}`.toLowerCase();
        if (!hay.includes(rq)) return false;
      }
      return true;
    });

    const recipRows = filteredRecips.length
      ? filteredRecips.map((r) => {
          const initial = (String(r.exact_display_name || r.target_identifier || "?").trim()[0] || "?").toUpperCase();
          return `<div class="ic-dev-item-row">` +
            `<div class="ic-dev-item-main">` +
              `<span class="ic-dev-avatar" aria-hidden="true">${esc(initial)}</span>` +
              `<div style="min-width:0;">` +
                `<div><strong>${esc(r.exact_display_name)}</strong>${r.target_identifier ? ` <span class="ic-muted">· <code>${esc(r.target_identifier)}</code></span>` : ""}</div>` +
                `<div class="ic-muted">${esc(r.app_name || r.app_package)} · Owner: ${esc(r.owner_account_display || r.owner_account_login || "Account")}${r.notes ? ` · Group/Notes: ${esc(r.notes)}` : ""}</div>` +
                `<div class="ic-dev-row-badges" style="margin-top:4px;">` +
                  (r.target_persona_name ? `<span class="ic-dev-badge ic-dev-badge-persona">Persona: ${esc(r.target_persona_name)}</span>` : "") +
                  (r.target_device_alias ? `<span class="ic-dev-badge">${esc(r.target_device_alias)}</span>` : "") +
                `</div>` +
              `</div>` +
            `</div>` +
            `<div class="ic-dev-item-actions">` +
              `<button type="button" class="ic-btn-xs ic-pill-danger" data-recip-delete="${esc(r.id)}" title="Remove recipient" aria-label="Delete recipient ${esc(r.exact_display_name)}">Delete</button>` +
            `</div>` +
          `</div>`;
        }).join("")
      : `<p class="ic-muted">No configured recipients match the current filter.</p>`;

    const defaultPkg = (devModal.recipAppFilter !== "all" && appPkgs.has(devModal.recipAppFilter))
      ? devModal.recipAppFilter
      : (Array.from(appPkgs.keys())[0] || "");
    const pkgOpts = Array.from(appPkgs.entries()).map(([pkg, lbl]) =>
      `<option value="${esc(pkg)}"${pkg === defaultPkg ? " selected" : ""}>${esc(lbl)} (${esc(pkg)})</option>`
    ).join("");
    const acctOpts = accounts.map((a) =>
      `<option value="${esc(a.id)}"${a.app_package === defaultPkg ? " selected" : ""}>${esc(a.display_name || a.login_identifier)} (${esc(appFriendlyNameByPackage(a.app_package) || a.scope)})</option>`
    ).join("");
    const personaOpts = `<option value="">None</option>` + (devModal.personas || []).map((p) =>
      `<option value="${esc(p.id)}">${esc(p.name)}</option>`
    ).join("");

    const quickAcctHtml = (!accounts.length || devModal.showQuickRecipAccount) ? `
      <form id="dev-quick-acct-form" class="ic-dev-section-card" style="background:#fafafa;">
        <div class="ic-dev-section-head">
          <h3>Quick-create owner account</h3>
          ${accounts.length ? `<button type="button" class="ic-btn-xs" data-recip-hide-quick-acct>Cancel</button>` : ""}
        </div>
        <div class="ic-field-row">
          <div class="ic-field">
            <label for="qacct-pkg-sel">Application *</label>
            <select id="qacct-pkg-sel" name="app_package">${pkgOpts}</select>
          </div>
          <div class="ic-field">
            <label for="qacct-disp">Account display name *</label>
            <input id="qacct-disp" name="display_name" type="text" maxlength="160" placeholder="e.g. Alice">
          </div>
        </div>
        <div class="ic-field-row">
          <div class="ic-field">
            <label for="qacct-ident">Login identifier / handle *</label>
            <input id="qacct-ident" name="login_identifier" type="text" maxlength="160" placeholder="e.g. +31600000001 or @test_alice">
          </div>
          <div class="ic-field" style="justify-content:flex-end;">
            <button type="submit" class="ic-pill ic-pill-run">Create &amp; select account</button>
          </div>
        </div>
      </form>` : "";

    panelHtml = `
      <div class="ic-dev-notice">
        <strong>Advisory suggestions only:</strong> Known recipients populate suggestions inside action configuration cards. Manual recipient values always remain allowed.
      </div>
      <div class="ic-dev-filter-bar">
        <div class="ic-dev-filter-pills" role="group" aria-label="Filter recipients by application">
          <button type="button" class="ic-chip${devModal.recipAppFilter === "all" ? " ic-chip-active" : ""}" data-recip-app="all">All</button>
          ${Array.from(appPkgs.entries()).map(([pkg, lbl]) =>
            `<button type="button" class="ic-chip${devModal.recipAppFilter === pkg ? " ic-chip-active" : ""}" data-recip-app="${esc(pkg)}">${esc(lbl)}</button>`
          ).join("")}
        </div>
      </div>
      <div class="ic-field">
        <input id="dev-recip-search" type="search" value="${esc(devModal.recipSearch)}" placeholder="Search known recipients..." aria-label="Search known recipients">
      </div>
      <div class="ic-dev-section-card">
        <div class="ic-dev-section-head"><h3>Known recipients (${filteredRecips.length})</h3></div>
        ${recipRows}
      </div>
      ${quickAcctHtml}
      <form id="dev-recip-form" class="ic-dev-section-card">
        <div class="ic-dev-section-head">
          <h3>+ Add recipient</h3>
          ${accounts.length && !devModal.showQuickRecipAccount ? `<button type="button" class="ic-btn-xs" data-recip-show-quick-acct>+ New owner account</button>` : ""}
        </div>
        ${accounts.length ? `
          <div class="ic-field-row">
            <div class="ic-field">
              <label for="recip-app-pkg">Application *</label>
              <select id="recip-app-pkg" name="app_package">${pkgOpts}</select>
            </div>
            <div class="ic-field">
              <label for="recip-owner-acct">Owner device account *</label>
              <select id="recip-owner-acct" name="owner_account_id">${acctOpts}</select>
            </div>
          </div>
          <div class="ic-field-row">
            <div class="ic-field">
              <label for="recip-name">Exact display name *</label>
              <input id="recip-name" name="exact_display_name" type="text" maxlength="160" placeholder="e.g. Bob Test">
            </div>
            <div class="ic-field">
              <label for="recip-ident">Target identifier (phone / handle)</label>
              <input id="recip-ident" name="target_identifier" type="text" maxlength="160" placeholder="e.g. +31600000002 or @bob">
            </div>
          </div>
          <div class="ic-field-row">
            <div class="ic-field">
              <label for="recip-persona">Linked test persona</label>
              <select id="recip-persona" name="target_persona_id">${personaOpts}</select>
            </div>
            <div class="ic-field">
              <label for="recip-group">Group / chat identifier (optional)</label>
              <input id="recip-group" name="group_identifier" type="text" maxlength="160" placeholder="e.g. Bench Group A">
            </div>
          </div>
          <div class="ic-dialog-actions" style="margin-top:4px;">
            <button type="submit" class="ic-pill ic-pill-run">Add recipient</button>
          </div>`
        : `<p class="ic-muted">Create an owner account above or <button type="button" class="ic-btn-xs" data-recip-goto-accounts>open the Accounts tab</button> first so recipients can bind to a handset identity.</p>`}
      </form>`;
  } else if (devModal.tab === "defaults") {
    const srcBadge = (k) => defSources[k] === "configured"
      ? `<span class="ic-prov-pill ic-prov-pill-cfg">Explicitly configured</span>`
      : `<span class="ic-prov-pill">Inherited</span>`;
    const ip = df.interruption_policy || {};
    panelHtml = `
      <div class="ic-dev-notice">
        <strong>Mandatory safety safeguards:</strong> Write authorisation, operator review requirements, non-storage of authentication secrets, and physical artefact confirmation remain enforced and cannot be disabled through device defaults.
        <details class="ic-hist-tech" style="margin-top:5px;">
          <summary>Technical control identifiers</summary>
          <pre>writes_authorized · review_policy · secret_storage · physical_artifact_confirmation</pre>
        </details>
      </div>
      <div class="ic-dev-section-card">
        <div class="ic-dev-section-head">
          <h3>Execution defaults</h3>
          <button type="button" class="ic-btn-xs" data-dev-reset-defaults>Reset to inherited</button>
        </div>
        <div class="ic-field-row">
          <div class="ic-field">
            <label for="dev-def-timeout">Default navigation timeout (seconds) ${srcBadge("timeout_s")}</label>
            <input id="dev-def-timeout" data-def-field="timeout_s" type="number" min="5" max="1800" value="${Number(df.timeout_s ?? 120)}">
          </div>
          <div class="ic-field">
            <label for="dev-def-onfail">Failure handling ${srcBadge("on_failure")}</label>
            <select id="dev-def-onfail" data-def-field="on_failure">
              <option value="stop"${df.on_failure === "stop" ? " selected" : ""}>Stop scenario</option>
              <option value="continue"${df.on_failure === "continue" ? " selected" : ""}>Continue other branches</option>
              <option value="skip_dependents"${df.on_failure === "skip_dependents" ? " selected" : ""}>Skip dependents</option>
            </select>
          </div>
        </div>
        <label class="ic-switch"><span>Capture screenshot ${srcBadge("capture_screenshot")}</span><input type="checkbox" data-def-bool="capture_screenshot"${df.capture_screenshot ? " checked" : ""}><span class="ic-switch-ui" aria-hidden="true"></span></label>
        <label class="ic-switch"><span>Record GTL logs ${srcBadge("record_gtl")}</span><input type="checkbox" data-def-bool="record_gtl"${df.record_gtl ? " checked" : ""}><span class="ic-switch-ui" aria-hidden="true"></span></label>
        <label class="ic-switch"><span>Require matching app version ${srcBadge("require_app_version")}</span><input type="checkbox" data-def-bool="require_app_version"${df.require_app_version ? " checked" : ""}><span class="ic-switch-ui" aria-hidden="true"></span></label>
      </div>
      <div class="ic-dev-section-card">
        <div class="ic-dev-section-head">
          <h3>Interruption policy</h3>
          ${srcBadge("interruption_policy")}
        </div>
        <div class="ic-field-row">
          <div class="ic-field">
            <label for="dev-ip-default">Default-app prompts</label>
            <select id="dev-ip-default" data-def-ip="default_app">
              <option value="dismiss"${ip.default_app === "dismiss" ? " selected" : ""}>Dismiss</option>
              <option value="stop"${ip.default_app === "stop" ? " selected" : ""}>Stop with diagnostic</option>
            </select>
          </div>
          <div class="ic-field">
            <label for="dev-ip-notif">Notification prompts</label>
            <select id="dev-ip-notif" data-def-ip="notifications">
              <option value="dismiss"${ip.notifications === "dismiss" ? " selected" : ""}>Dismiss</option>
              <option value="deny"${ip.notifications === "deny" ? " selected" : ""}>Deny</option>
              <option value="stop"${ip.notifications === "stop" ? " selected" : ""}>Stop with diagnostic</option>
            </select>
          </div>
        </div>
        <div class="ic-field-row">
          <div class="ic-field">
            <label for="dev-ip-perm">OS permissions (never auto-granted)</label>
            <select id="dev-ip-perm" data-def-ip="permissions">
              <option value="stop"${ip.permissions === "stop" ? " selected" : ""}>Stop with diagnostic</option>
              <option value="deny"${ip.permissions === "deny" ? " selected" : ""}>Deny</option>
              <option value="manual"${ip.permissions === "manual" ? " selected" : ""}>Pause for operator</option>
            </select>
          </div>
          <div class="ic-field">
            <label for="dev-ip-session">Session expiry / verification</label>
            <select id="dev-ip-session" data-def-ip="session">
              <option value="stop"${ip.session === "stop" ? " selected" : ""}>Stop with diagnostic</option>
              <option value="manual"${ip.session === "manual" ? " selected" : ""}>Pause for operator</option>
            </select>
          </div>
        </div>
      </div>`;
  } else if (devModal.tab === "history") {
    const items = ws.history?.items || [];
    const epochs = ws.epochs || [];
    const activeEp = epochs.find((ep) => ep.id === (ws.selected_epoch_id || ws.active_epoch_id));
    const epochSelect = epochs.length > 1
      ? `<div class="ic-field" style="margin-bottom:8px;"><label for="dev-hist-epoch">Lifecycle epoch</label><select id="dev-hist-epoch">${epochs.map((ep) =>
          `<option value="${esc(ep.id)}"${ep.id === ws.selected_epoch_id ? " selected" : ""}>${esc(ep.label)}${ep.is_active ? " (active)" : ""}</option>`
        ).join("")}</select></div>`
      : "";
    const devDisplay = ov.alias || dev.alias || dev.model || "Device";
    const histRows = items.length
      ? `<div class="ic-hist-timeline">` + items.map((ev) => {
          const d = ev.details || {};
          let title = ev.activity_label || "Device activity";
          let desc = ev.summary || ev.activity_label || "";
          let glyph = "○";
          if (ev.activity_type === "device_prepared") {
            title = "Device registered";
            glyph = "📱";
            if (d.transport) {
              desc = `${devDisplay} discovered through ${d.transport}${d.android ? ` (Android ${d.android})` : ""}.`;
            } else if (/^Discovered and registered/i.test(desc)) {
              desc = `${devDisplay} discovered and registered.`;
            }
          } else if (ev.activity_type === "app_updated") {
            title = "Application updated";
            glyph = "⊞";
          } else if (ev.activity_type === "setting_changed") {
            glyph = "⚙";
            if (d.persona_name) {
              title = "Test persona assigned";
              desc = `${d.persona_name} assigned to ${devDisplay}.`;
            } else if ("defaults" in d) {
              title = "Execution defaults updated";
              desc = `Updated default timeouts, evidence, or interruption settings for ${devDisplay}.`;
            }
          } else if (ev.activity_type === "device_reset") {
            title = "Lifecycle epoch started";
            glyph = "↺";
          } else if (ev.activity_type === "account_saved" || /account/i.test(desc)) {
            title = "Test account configured";
            glyph = "👤";
          } else if (/recipient/i.test(desc)) {
            title = "Recipient updated";
            glyph = "✉";
          }
          const stamp = ev.occurred_at ? new Date(ev.occurred_at).toLocaleString(undefined, { dateStyle: "long", timeStyle: "medium" }) : "";
          const techObj = {
            activity_type: ev.activity_type,
            actor: ev.actor || "system",
            source: ev.source || "manual",
            ...(ev.app_package ? { app_package: ev.app_package } : {}),
            ...(ev.run_id ? { run_id: ev.run_id } : {}),
            ...(ev.occurred_at ? { occurred_at: ev.occurred_at } : {}),
            ...(Object.keys(d).length ? { details: d } : {}),
          };
          return `<div class="ic-hist-item">` +
            `<span class="ic-hist-icon" aria-hidden="true">${glyph}</span>` +
            `<div class="ic-hist-title">${esc(title)}</div>` +
            `<div class="ic-hist-meta">${esc(stamp)}${ev.actor ? ` · ${esc(ev.actor)}` : ""}</div>` +
            `<div class="ic-hist-body">${esc(desc)}</div>` +
            `<details class="ic-hist-tech"><summary>Technical details</summary><pre>${esc(JSON.stringify(techObj, null, 2))}</pre></details>` +
          `</div>`;
        }).join("") + `</div>`
      : `<p class="ic-muted">No profile, inventory, account, recipient, or epoch events recorded yet.</p>`;

    panelHtml = `
      ${epochSelect}
      <div class="ic-dev-section-card">
        <div class="ic-dev-section-head">
          <div>
            <h3>Device history</h3>
            <div class="ic-muted" style="font-size:11.5px;">${esc(activeEp?.label || "Current lifecycle · Initial configuration")}</div>
          </div>
          <span class="ic-muted" style="font-size:11.5px;">${items.length} event${items.length === 1 ? "" : "s"}</span>
        </div>
        ${histRows}
      </div>`;
  }

  shell.innerHTML = `
    <div class="ic-dev-modal-head">
      <div class="ic-dev-head-id">
        <span class="ic-dev-plat-box">${appLogo(platKey, 26)}</span>
        <div class="ic-dev-head-copy">
          <div class="ic-dev-head-title-row">
            <h2 id="dev-modal-title">${esc(ov.alias || dev.alias || dev.model || "Device")}</h2>
            ${connPill}
            <span class="ic-dev-badge">Profile rev ${Number(ws.profile_revision || 1)}</span>
            <span id="dev-modal-dirty-pill" class="ic-dev-dirty-pill"${devModal.dirty ? "" : " hidden"}>Unsaved changes</span>
          </div>
          <div class="ic-dev-head-sub">${esc(mfgLine)}</div>
        </div>
      </div>
      <button type="button" class="ic-dialog-x" data-dev-close aria-label="Close">×</button>
    </div>
    ${discardAlert}${deleteConfirmAlert}${conflictAlert}${recAlert}
    <div class="ic-dev-modal-body">
      <nav class="ic-dev-rail" role="tablist" aria-label="Device configuration sections">${railHtml}</nav>
      <div class="ic-dev-panel" role="tabpanel">${panelHtml}</div>
    </div>
    <div class="ic-dev-modal-foot">
      <span id="dev-modal-foot-note" class="ic-muted">${devModal.dirty ? "Overview & defaults have unsaved changes" : (ws.is_historical_epoch ? "Viewing historical lifecycle epoch · Accounts & recipients save immediately" : "Accounts & recipients save immediately · Overview & defaults saved")}</span>
      <div style="display:flex;gap:8px;align-items:center;">
        <button type="button" class="ic-pill" data-dev-close>Close</button>
        <button type="button" id="dev-save-profile-btn" class="ic-pill ic-pill-run"${devModal.dirty ? "" : " disabled"}>Save overview &amp; defaults</button>
      </div>
    </div>`;
}

function renderPersonasModalContent(shell) {
  const personas = devModal.personas || [];
  const editing = devModal.editingPersonaId ? personas.find((p) => p.id === devModal.editingPersonaId) : null;
  if (!devModal.personaHandlesDraft.length && editing?.handles) {
    devModal.personaHandlesDraft = Object.entries(editing.handles).map(([pkg, val]) => {
      if (typeof val === "string") return { pkg, login_identifier: val, display_name: "" };
      return { pkg, login_identifier: val?.login_identifier || val?.handle || "", display_name: val?.display_name || "" };
    });
  }
  const handleRowsHtml = (devModal.personaHandlesDraft || []).map((h, idx) =>
    `<div class="ic-field-row" style="grid-template-columns:1fr 1fr 1fr auto;align-items:end;margin-bottom:6px;" data-per-handle-row="${idx}">` +
      `<div class="ic-field" style="margin:0;"><label>App / package</label><input type="text" data-ph-pkg="${idx}" value="${esc(h.pkg)}" placeholder="com.whatsapp or whatsapp"></div>` +
      `<div class="ic-field" style="margin:0;"><label>Identifier / handle</label><input type="text" data-ph-login="${idx}" value="${esc(h.login_identifier)}" placeholder="+31600000001"></div>` +
      `<div class="ic-field" style="margin:0;"><label>Display name</label><input type="text" data-ph-disp="${idx}" value="${esc(h.display_name)}" placeholder="Alice"></div>` +
      `<button type="button" class="ic-btn-xs ic-pill-danger" data-ph-remove="${idx}" aria-label="Remove handle">×</button>` +
    `</div>`
  ).join("");

  const devOpts = `<option value="">None (reusable across any device)</option>` +
    (state.devices || []).map((d) =>
      `<option value="${esc(d.id)}"${d.id === (editing?.default_device_id || "") ? " selected" : ""}>${esc(d.alias)}</option>`
    ).join("");

  const listHtml = personas.length
    ? personas.map((p) => {
        const handleSummary = Object.entries(p.handles || {}).map(([k, v]) =>
          `${k}: ${typeof v === "string" ? v : (v.display_name || v.login_identifier || "")}`
        ).join(" · ");
        return `<div class="ic-dev-item-row">` +
          `<div class="ic-dev-item-main">` +
            `<span class="ic-dev-avatar" aria-hidden="true">${esc((p.name?.[0] || "P").toUpperCase())}</span>` +
            `<div style="min-width:0;">` +
              `<div><strong>${esc(p.name)}</strong>${p.default_device_alias ? ` <span class="ic-dev-badge">${esc(p.default_device_alias)}</span>` : ""}</div>` +
              `${p.notes ? `<div class="ic-muted">${esc(p.notes)}</div>` : ""}` +
              `${handleSummary ? `<div class="ic-muted">Handles: <code>${esc(handleSummary)}</code></div>` : ""}` +
            `</div>` +
          `</div>` +
          `<div class="ic-dev-item-actions">` +
            `<button type="button" class="ic-btn-xs" data-per-edit="${esc(p.id)}">Edit</button>` +
            `<button type="button" class="ic-btn-xs ic-pill-danger" data-per-delete="${esc(p.id)}">Delete</button>` +
          `</div>` +
        `</div>`;
      }).join("")
    : `<p class="ic-muted">No synthetic test personas created yet (e.g. Alice, Bob, Charlie).</p>`;

  const perDeleteAlert = devModal.pendingDelete?.kind === "persona"
    ? `<div id="dev-delete-confirm-bar" class="ic-dev-inline-alert ic-dev-inline-alert-warn" role="alert">` +
        `<span><strong>Delete persona '${esc(devModal.pendingDelete.label)}'?</strong> Removes this synthetic identity from device profiles; historical execution records and captured evidence remain intact.</span>` +
        `<div style="display:flex;gap:6px;flex-wrap:wrap;">` +
          `<button type="button" class="ic-btn-xs" data-dev-del-cancel>Cancel</button>` +
          `<button type="button" class="ic-btn-xs ic-pill-danger" data-dev-del-confirm>Confirm delete</button>` +
        `</div>` +
      `</div>`
    : "";

  shell.innerHTML = `
    <div class="ic-dev-modal-head">
      <div class="ic-dev-head-id">
        <div class="ic-dev-head-copy">
          <div class="ic-dev-head-title-row">
            <h2 id="dev-modal-title">Test Personas</h2>
            <span class="ic-dev-badge">${personas.length} configured</span>
          </div>
          <div class="ic-dev-head-sub">Reusable synthetic identities (Alice, Bob, Charlie) with optional non-secret per-app handles.</div>
        </div>
      </div>
      <div style="display:flex;gap:6px;align-items:center;">
        ${devModal.returnDeviceId ? `<button type="button" class="ic-btn-xs" data-per-back-device>← Back to device</button>` : ""}
        <button type="button" class="ic-dialog-x" data-dev-close aria-label="Close">×</button>
      </div>
    </div>
    ${perDeleteAlert}
    <div class="ic-dev-panel" style="max-height:72vh;">
      <div class="ic-dev-section-card">
        <div class="ic-dev-section-head"><h3>Configured personas</h3></div>
        ${listHtml}
      </div>
      <form id="dev-persona-form" class="ic-dev-section-card">
        <div class="ic-dev-section-head">
          <h3>${editing ? `Edit persona — ${esc(editing.name)}` : "+ Create test persona"}</h3>
          ${editing ? `<button type="button" class="ic-btn-xs" data-per-cancel-edit>New persona</button>` : ""}
        </div>
        <input type="hidden" name="persona_id" value="${esc(editing?.id || "")}">
        <input type="hidden" name="persona_ver" value="${esc(editing?.version ?? "")}">
        <div class="ic-field-row">
          <div class="ic-field">
            <label for="per-form-name">Persona name *</label>
            <input id="per-form-name" name="name" type="text" maxlength="80" placeholder="e.g. Alice" value="${esc(editing?.name || "")}">
          </div>
          <div class="ic-field">
            <label for="per-form-dev">Default device</label>
            <select id="per-form-dev" name="default_device_id">${devOpts}</select>
          </div>
        </div>
        <div class="ic-field">
          <label for="per-form-notes">Notes</label>
          <textarea id="per-form-notes" name="notes" rows="2" maxlength="1200" placeholder="Synthetic test persona description...">${esc(editing?.notes || "")}</textarea>
        </div>
        <div class="ic-field">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
            <label>Per-app handles (non-secret identifiers only)</label>
            <button type="button" class="ic-btn-xs" data-ph-add>+ Add handle</button>
          </div>
          <div id="per-handles-wrap">${handleRowsHtml || `<div class="ic-muted">No per-app handles added.</div>`}</div>
        </div>
        <div class="ic-dialog-actions">
          <button type="submit" class="ic-pill ic-pill-run">${editing ? "Update persona" : "Save persona"}</button>
        </div>
      </form>
    </div>
    <div class="ic-dev-modal-foot">
      <span class="ic-muted">Personas never store passwords, PINs, OTPs, or tokens.</span>
      <button type="button" class="ic-pill" data-dev-close>Close</button>
    </div>`;
}

async function resolveReconciliationFromUi(recId, actionType, scopePrefix) {
  try {
    if (actionType === "associate") {
      const devSel = $(`#${CSS.escape(scopePrefix)}-rec-sel-${CSS.escape(recId)}`);
      const deviceId = devSel?.value || "";
      if (!deviceId) { toast("Select an existing device profile first.", true); return; }
      await api(`reconciliations/${encodeURIComponent(recId)}/resolve`, {
        action: "link_existing",
        resolution: "associate",
        device_id: deviceId,
      });
      toast("Associated discovered handset with existing device profile.");
    } else {
      const aliasInp = $(`#${CSS.escape(scopePrefix)}-rec-alias-${CSS.escape(recId)}`);
      const alias = String(aliasInp?.value || "").trim();
      await api(`reconciliations/${encodeURIComponent(recId)}/resolve`, {
        action: "create_new",
        resolution: "new_device",
        alias,
      });
      toast("Registered discovered handset as a new device profile.");
    }
    await refreshDevicesAndReconciliations();
    if ($("#device-config-modal")?.open && devModal.mode === "device") {
      await reloadDeviceModalWorkspace();
    }
  } catch (err) {
    toast(err.message, true);
  }
}

function bindDeviceConfigModal() {
  const dlg = $("#device-config-modal");
  if (!dlg) return;

  dlg.addEventListener("cancel", (e) => {
    if (devModal.pendingDelete) {
      e.preventDefault();
      devModal.pendingDelete = null;
      renderDeviceConfigModal();
      return;
    }
    if (devModal.mode === "device" && devModal.dirty) {
      e.preventDefault();
      devModal.confirmDiscard = true;
      devModal.pendingAction = null;
      renderDeviceConfigModal();
    } else {
      devModal.dirty = false;
    }
  });

  dlg.addEventListener("click", async (e) => {
    if (e.target === dlg) {
      attemptCloseDeviceModal();
      return;
    }
    if (e.target.closest("[data-dev-close]")) {
      attemptCloseDeviceModal();
      return;
    }
    if (e.target.closest("[data-dev-keep-editing]")) {
      devModal.confirmDiscard = false;
      devModal.pendingAction = null;
      renderDeviceConfigModal();
      return;
    }
    if (e.target.closest("[data-dev-discard-close]")) {
      const nextAct = devModal.pendingAction;
      devModal.dirty = false;
      devModal.confirmDiscard = false;
      devModal.pendingAction = null;
      if (typeof nextAct === "function") {
        await nextAct();
      } else {
        dlg.close();
      }
      return;
    }
    if (e.target.closest("[data-dev-save-close]")) {
      const nextAct = devModal.pendingAction;
      if (typeof nextAct === "function") {
        const ok = await saveDeviceModalProfile(false);
        if (ok) {
          devModal.pendingAction = null;
          await nextAct();
        }
      } else {
        await saveDeviceModalProfile(true);
      }
      return;
    }
    if (e.target.closest("[data-dev-del-cancel]")) {
      devModal.pendingDelete = null;
      renderDeviceConfigModal();
      return;
    }
    if (e.target.closest("[data-dev-del-confirm]")) {
      const pd = devModal.pendingDelete;
      if (!pd) return;
      devModal.pendingDelete = null;
      try {
        if (pd.kind === "account") {
          await api(`accounts/${encodeURIComponent(pd.id)}/delete`, {});
          if (devModal.editingAccountId === pd.id) devModal.editingAccountId = "";
          await reloadDeviceModalWorkspace();
          scheduleValidation(20);
          toast("Deleted test account.");
        } else if (pd.kind === "recipient") {
          await api(`contacts/${encodeURIComponent(pd.id)}/delete`, {});
          await reloadDeviceModalWorkspace();
          scheduleValidation(20);
          toast("Deleted recipient.");
        } else if (pd.kind === "persona") {
          await api(`personas/${encodeURIComponent(pd.id)}/delete`, {});
          if (devModal.editingPersonaId === pd.id) devModal.editingPersonaId = "";
          devModal.personas = await api("personas");
          state.personas = devModal.personas;
          await refreshDevicesAndReconciliations();
          renderDeviceConfigModal();
          toast("Deleted test persona.");
        }
      } catch (err) { toast(err.message, true); renderDeviceConfigModal(); }
      return;
    }
    if (e.target.closest("[data-dev-reload-latest]")) {
      await reloadDeviceModalWorkspace({ preserveDirty: false });
      toast("Reloaded latest device profile.");
      return;
    }
    if (e.target.id === "dev-save-profile-btn") {
      await saveDeviceModalProfile(false);
      return;
    }
    const tabBtn = e.target.closest("[data-dev-tab]");
    if (tabBtn) {
      devModal.tab = tabBtn.dataset.devTab;
      renderDeviceConfigModal();
      return;
    }
    const openPerBtn = e.target.closest("[data-open-personas]");
    if (openPerBtn) {
      const curDev = devModal.deviceId;
      const startNew = openPerBtn.dataset.openPersonas === "new";
      const proceed = () => openPersonasManagerModal(curDev, startNew);
      if (devModal.mode === "device" && devModal.dirty) {
        devModal.confirmDiscard = true;
        devModal.pendingAction = proceed;
        renderDeviceConfigModal();
        return;
      }
      await proceed();
      return;
    }
    if (e.target.closest("[data-per-back-device]")) {
      if (devModal.returnDeviceId) {
        await openDeviceConfigModal(devModal.returnDeviceId, "overview");
      }
      return;
    }
    const recAssoc = e.target.closest("[data-rec-associate]");
    if (recAssoc) {
      await resolveReconciliationFromUi(recAssoc.dataset.recAssociate, "associate", recAssoc.dataset.recScope || "modal");
      return;
    }
    const recNew = e.target.closest("[data-rec-new]");
    if (recNew) {
      await resolveReconciliationFromUi(recNew.dataset.recNew, "new_device", recNew.dataset.recScope || "modal");
      return;
    }
    const acctConfirm = e.target.closest("[data-acct-confirm]");
    if (acctConfirm) {
      try {
        await api(`accounts/${encodeURIComponent(acctConfirm.dataset.acctConfirm)}/confirm`, { actor: "practitioner" });
        await reloadDeviceModalWorkspace();
        scheduleValidation(20);
        toast("Manual device login confirmed.");
      } catch (err) { toast(err.message, true); }
      return;
    }
    const acctEdit = e.target.closest("[data-acct-edit]");
    if (acctEdit) {
      devModal.editingAccountId = acctEdit.dataset.acctEdit;
      devModal.showAddAccountForm = true;
      renderDeviceConfigModal();
      $("#acct-disp")?.focus();
      return;
    }
    if (e.target.closest("[data-acct-show-form]")) {
      devModal.editingAccountId = "";
      devModal.showAddAccountForm = true;
      renderDeviceConfigModal();
      $("#acct-pkg-sel")?.focus();
      return;
    }
    if (e.target.closest("[data-acct-cancel-edit]")) {
      devModal.editingAccountId = "";
      devModal.showAddAccountForm = false;
      renderDeviceConfigModal();
      return;
    }
    if (e.target.closest("[data-recip-show-quick-acct]")) {
      devModal.showQuickRecipAccount = true;
      renderDeviceConfigModal();
      $("#qacct-disp")?.focus();
      return;
    }
    if (e.target.closest("[data-recip-hide-quick-acct]")) {
      devModal.showQuickRecipAccount = false;
      renderDeviceConfigModal();
      return;
    }
    if (e.target.closest("[data-recip-goto-accounts]")) {
      devModal.returnToTab = "recipients";
      devModal.showAddAccountForm = true;
      devModal.tab = "accounts";
      renderDeviceConfigModal();
      $("#acct-pkg-sel")?.focus();
      return;
    }
    const acctDel = e.target.closest("[data-acct-delete]");
    if (acctDel) {
      const aid = acctDel.dataset.acctDelete;
      const acctObj = (devModal.workspace?.accounts || []).find((a) => a.id === aid);
      const lbl = acctObj?.display_name || acctObj?.login_identifier || acctObj?.app_package || "account";
      devModal.pendingDelete = { kind: "account", id: aid, label: lbl };
      renderDeviceConfigModal();
      $("#device-config-modal [data-dev-del-cancel]")?.focus();
      return;
    }
    const appFilterBtn = e.target.closest("[data-app-filter]");
    if (appFilterBtn) {
      devModal.appFilter = appFilterBtn.dataset.appFilter;
      renderDeviceConfigModal();
      return;
    }
    const recipAppBtn = e.target.closest("[data-recip-app]");
    if (recipAppBtn) {
      devModal.recipAppFilter = recipAppBtn.dataset.recipApp;
      renderDeviceConfigModal();
      return;
    }
    const recipDel = e.target.closest("[data-recip-delete]");
    if (recipDel) {
      const rid = recipDel.dataset.recipDelete;
      const rObj = (devModal.workspace?.recipients || devModal.workspace?.contacts || []).find((c) => c.id === rid);
      const lbl = rObj?.exact_display_name || rObj?.target_identifier || "recipient";
      devModal.pendingDelete = { kind: "recipient", id: rid, label: lbl };
      renderDeviceConfigModal();
      $("#device-config-modal [data-dev-del-cancel]")?.focus();
      return;
    }
    if (e.target.closest("[data-dev-reset-defaults]")) {
      try {
        const ws = devModal.workspace;
        const prevOverview = devModal.dirty && devModal.draftOverview ? { ...devModal.draftOverview } : null;
        const updated = await api(`devices/${encodeURIComponent(devModal.deviceId)}/update`, {
          expected_version: ws.profile_revision,
          defaults: null,
        });
        devModal.workspace = updated;
        seedDevModalDrafts(updated);
        if (prevOverview) {
          devModal.draftOverview = prevOverview;
          recomputeDevModalDirty();
        }
        renderDeviceConfigModal();
        scheduleValidation(20);
        toast("Reset device execution defaults to inherited baseline.");
      } catch (err) { toast(err.message, true); }
      return;
    }
    if (e.target.closest("[data-ph-add]")) {
      devModal.personaHandlesDraft.push({ pkg: "", login_identifier: "", display_name: "" });
      renderDeviceConfigModal();
      return;
    }
    const phRem = e.target.closest("[data-ph-remove]");
    if (phRem) {
      devModal.personaHandlesDraft.splice(Number(phRem.dataset.phRemove), 1);
      renderDeviceConfigModal();
      return;
    }
    const perEdit = e.target.closest("[data-per-edit]");
    if (perEdit) {
      devModal.editingPersonaId = perEdit.dataset.perEdit;
      devModal.personaHandlesDraft = [];
      renderDeviceConfigModal();
      $("#per-form-name")?.focus();
      return;
    }
    if (e.target.closest("[data-per-cancel-edit]")) {
      devModal.editingPersonaId = "";
      devModal.personaHandlesDraft = [];
      renderDeviceConfigModal();
      return;
    }
    const perDel = e.target.closest("[data-per-delete]");
    if (perDel) {
      const pid = perDel.dataset.perDelete;
      const pObj = (devModal.personas || []).find((p) => p.id === pid);
      devModal.pendingDelete = { kind: "persona", id: pid, label: pObj?.name || "persona" };
      renderDeviceConfigModal();
      $("#device-config-modal [data-dev-del-cancel]")?.focus();
      return;
    }
  });

  dlg.addEventListener("input", (e) => {
    const ovField = e.target?.dataset?.ovField;
    if (ovField && devModal.draftOverview) {
      devModal.draftOverview[ovField] = e.target.value;
      if (ovField === "alias") {
        const titleEl = $("#dev-modal-title");
        if (titleEl) titleEl.textContent = e.target.value.trim() || devModal.workspace?.device?.model || "Device";
      }
      markDevModalDirty();
      return;
    }
    const defField = e.target?.dataset?.defField;
    if (defField && devModal.draftDefaults) {
      devModal.draftDefaults[defField] = defField === "timeout_s" ? Number(e.target.value || 120) : e.target.value;
      devModal.defaultsTouched = true;
      markDevModalDirty();
      return;
    }
    if (e.target.id === "dev-app-search") {
      const pos = e.target.selectionStart;
      devModal.appSearch = e.target.value;
      renderDeviceConfigModal();
      const el = $("#dev-app-search");
      if (el) { el.focus(); el.setSelectionRange?.(pos, pos); }
      return;
    }
    if (e.target.id === "dev-recip-search") {
      const pos = e.target.selectionStart;
      devModal.recipSearch = e.target.value;
      renderDeviceConfigModal();
      const el = $("#dev-recip-search");
      if (el) { el.focus(); el.setSelectionRange?.(pos, pos); }
      return;
    }
    if (e.target.dataset.phPkg !== undefined) {
      devModal.personaHandlesDraft[Number(e.target.dataset.phPkg)].pkg = e.target.value;
    } else if (e.target.dataset.phLogin !== undefined) {
      devModal.personaHandlesDraft[Number(e.target.dataset.phLogin)].login_identifier = e.target.value;
    } else if (e.target.dataset.phDisp !== undefined) {
      devModal.personaHandlesDraft[Number(e.target.dataset.phDisp)].display_name = e.target.value;
    }
  });

  dlg.addEventListener("change", async (e) => {
    if (e.target?.dataset?.ovField) {
      devModal.draftOverview[e.target.dataset.ovField] = e.target.value;
      markDevModalDirty();
      return;
    }
    if (e.target?.dataset?.defField) {
      devModal.draftDefaults[e.target.dataset.defField] = e.target.dataset.defField === "timeout_s"
        ? Number(e.target.value || 120)
        : e.target.value;
      devModal.defaultsTouched = true;
      markDevModalDirty();
      return;
    }
    if (e.target?.dataset?.defBool) {
      devModal.draftDefaults[e.target.dataset.defBool] = Boolean(e.target.checked);
      devModal.defaultsTouched = true;
      markDevModalDirty();
      return;
    }
    if (e.target?.dataset?.defIp) {
      devModal.draftDefaults.interruption_policy[e.target.dataset.defIp] = e.target.value;
      devModal.defaultsTouched = true;
      markDevModalDirty();
      return;
    }
    if (e.target.id === "dev-show-sys-pkgs") {
      devModal.showSystemPackages = Boolean(e.target.checked);
      renderDeviceConfigModal();
      return;
    }
    if (e.target.id === "dev-hist-epoch") {
      const targetEpoch = e.target.value;
      const curEpoch = devModal.epochId || "";
      const proceed = async () => {
        devModal.epochId = targetEpoch;
        await reloadDeviceModalWorkspace({ preserveDirty: false });
      };
      if (devModal.mode === "device" && devModal.dirty) {
        e.target.value = curEpoch;
        devModal.confirmDiscard = true;
        devModal.pendingAction = proceed;
        renderDeviceConfigModal();
        return;
      }
      await proceed();
      return;
    }
    if (e.target.id === "recip-app-pkg") {
      const acctSel = $("#recip-owner-acct");
      const accts = devModal.workspace?.accounts || [];
      const match = accts.find((a) => a.app_package === e.target.value);
      if (acctSel && match) acctSel.value = match.id;
      return;
    }
  });

  dlg.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (e.target.id === "dev-acct-form") {
      const fd = new FormData(e.target);
      const acctId = String(fd.get("acct_id") || "").trim();
      const expectedVer = String(fd.get("acct_ver") || "").trim();
      const payload = {
        device_id: devModal.deviceId,
        epoch_id: devModal.workspace?.selected_epoch_id || devModal.workspace?.active_epoch_id || "",
        scope: String(fd.get("scope") || "app_account"),
        platform: devModal.workspace?.device?.platform || "android",
        app_package: String(fd.get("app_package") || "").trim(),
        display_name: String(fd.get("display_name") || "").trim(),
        login_identifier: String(fd.get("login_identifier") || "").trim(),
        status: "configured",
      };
      if (acctId) {
        payload.id = acctId;
        if (expectedVer) payload.expected_version = Number(expectedVer);
      }
      try {
        await api("accounts", payload);
        devModal.editingAccountId = "";
        devModal.showAddAccountForm = false;
        const returnTab = devModal.returnToTab || "";
        devModal.returnToTab = "";
        if (returnTab) devModal.tab = returnTab;
        await reloadDeviceModalWorkspace();
        scheduleValidation(20);
        playSound("interface", "save");
        toast("Saved test account.");
      } catch (err) { toast(err.message, true); }
      return;
    }
    if (e.target.id === "dev-quick-acct-form") {
      const fd = new FormData(e.target);
      const pkg = String(fd.get("app_package") || "").trim();
      const payload = {
        device_id: devModal.deviceId,
        epoch_id: devModal.workspace?.selected_epoch_id || devModal.workspace?.active_epoch_id || "",
        scope: "app_account",
        platform: devModal.workspace?.device?.platform || "android",
        app_package: pkg,
        display_name: String(fd.get("display_name") || "").trim(),
        login_identifier: String(fd.get("login_identifier") || "").trim(),
        status: "configured",
      };
      try {
        const created = await api("accounts", payload);
        devModal.showQuickRecipAccount = false;
        await reloadDeviceModalWorkspace();
        const acctSel = $("#recip-owner-acct");
        if (acctSel && created?.id) acctSel.value = created.id;
        const pkgSel = $("#recip-app-pkg");
        if (pkgSel && pkg) pkgSel.value = pkg;
        scheduleValidation(20);
        playSound("interface", "save");
        toast("Created account and selected it for recipient binding.");
      } catch (err) { toast(err.message, true); }
      return;
    }
    if (e.target.id === "dev-recip-form") {
      const fd = new FormData(e.target);
      const grp = String(fd.get("group_identifier") || "").trim();
      const payload = {
        owner_account_id: String(fd.get("owner_account_id") || "").trim(),
        app_package: String(fd.get("app_package") || "").trim(),
        exact_display_name: String(fd.get("exact_display_name") || "").trim(),
        target_identifier: String(fd.get("target_identifier") || "").trim(),
        target_persona_id: String(fd.get("target_persona_id") || "").trim(),
        group_identifier: grp,
        notes: grp,
      };
      try {
        await api("contacts", payload);
        await reloadDeviceModalWorkspace();
        scheduleValidation(20);
        playSound("interface", "save");
        toast("Added recipient.");
      } catch (err) { toast(err.message, true); }
      return;
    }
    if (e.target.id === "dev-persona-form") {
      const fd = new FormData(e.target);
      const pid = String(fd.get("persona_id") || "").trim();
      const pver = String(fd.get("persona_ver") || "").trim();
      const handles = {};
      for (const h of devModal.personaHandlesDraft || []) {
        const pkg = String(h.pkg || "").trim();
        const login = String(h.login_identifier || "").trim();
        const disp = String(h.display_name || "").trim();
        if (pkg && (login || disp)) {
          handles[pkg] = { login_identifier: login, display_name: disp || login };
        }
      }
      const payload = {
        name: String(fd.get("name") || "").trim(),
        default_device_id: String(fd.get("default_device_id") || "").trim(),
        notes: String(fd.get("notes") || "").trim(),
        handles,
      };
      if (pid) {
        payload.id = pid;
        if (pver) payload.expected_version = Number(pver);
      }
      try {
        const saved = await api("personas", payload);
        devModal.editingPersonaId = "";
        devModal.personaHandlesDraft = [];
        devModal.personas = await api("personas");
        state.personas = devModal.personas;
        await refreshDevicesAndReconciliations();
        if (devModal.returnDeviceId && !pid) {
          // Return straight back to device overview if triggered via "+ New persona"
          await openDeviceConfigModal(devModal.returnDeviceId, "overview");
          if (devModal.draftOverview) {
            devModal.draftOverview.persona_id = saved.id;
            markDevModalDirty();
            renderDeviceConfigModal();
          }
        } else {
          renderDeviceConfigModal();
        }
        playSound("interface", "save");
        toast(`Saved persona '${saved.name}'.`);
      } catch (err) { toast(err.message, true); }
    }
  });
}

function switchInventoryTab(tab) {
  state.inventoryTab = tab === "blueprints" ? "blueprints" : "actions";
  const actTab = $("#inv-tab-actions");
  const bpTab = $("#inv-tab-blueprints");
  const actPane = $("#inv-actions-pane");
  const bpPane = $("#inv-blueprints-pane");
  const platFilter = $("#platform-filter");
  const origFilter = $("#origin-filter");
  const isBp = state.inventoryTab === "blueprints";
  state.search = isBp ? (state.bpSearch || "") : (state.actSearch || "");
  const searchInput = $("#inv-search");
  if (searchInput && searchInput.value !== state.search) {
    searchInput.value = state.search;
  }
  actTab?.classList.toggle("ic-inv-tab-active", !isBp);
  bpTab?.classList.toggle("ic-inv-tab-active", isBp);
  actTab?.setAttribute("aria-selected", String(!isBp));
  bpTab?.setAttribute("aria-selected", String(isBp));
  if (platFilter) platFilter.hidden = isBp;
  if (origFilter) origFilter.hidden = isBp;
  if (actPane) actPane.hidden = isBp;
  if (bpPane) bpPane.hidden = !isBp;
  renderInventory();
}

function bookLineage(bookId) {
  const map = new Map((state.blueprintBooks || []).map((b) => [b.id, b]));
  const chain = [];
  const seen = new Set();
  let cur = bookId || "";
  while (cur && map.has(cur) && !seen.has(cur)) {
    seen.add(cur);
    const bk = map.get(cur);
    chain.unshift(bk);
    cur = bk.parent_book_id || "";
  }
  return chain;
}

function renderBookOptionsHtml(selectedBookId = "", excludeBookId = "") {
  const books = state.blueprintBooks || [];
  const childrenMap = new Map();
  for (const b of books) {
    const pid = b.parent_book_id || "";
    if (!childrenMap.has(pid)) childrenMap.set(pid, []);
    childrenMap.get(pid).push(b);
  }
  const opts = [`<option value=""${selectedBookId === "" ? " selected" : ""}>Main library (no book)</option>`];
  const walk = (pid, depth) => {
    for (const b of (childrenMap.get(pid) || [])) {
      if (b.id === excludeBookId) continue;
      const pad = depth > 0 ? `${"— ".repeat(depth)}` : "";
      opts.push(`<option value="${esc(b.id)}"${selectedBookId === b.id ? " selected" : ""}>${esc(pad + b.name)}</option>`);
      walk(b.id, depth + 1);
    }
  };
  walk("", 0);
  return opts.join("");
}

function _descendantBookIds(rootBookId, books = state.blueprintBooks || []) {
  const scope = new Set();
  if (!rootBookId) return scope;
  const queue = [rootBookId];
  while (queue.length) {
    const cur = queue.shift();
    if (!cur || scope.has(cur)) continue;
    scope.add(cur);
    for (const b of books) {
      if ((b.parent_book_id || "") === cur && !scope.has(b.id)) {
        queue.push(b.id);
      }
    }
  }
  return scope;
}

function renderBlueprintInventory() {
  const q = (state.bpSearch ?? state.search ?? "").trim().toLowerCase();
  const books = state.blueprintBooks || [];
  const bps = state.blueprints || [];
  const tabCountEl = $("#bp-tab-count");
  if (tabCountEl) tabCountEl.textContent = String(bps.length);

  if (state.currentBookId && !books.some((b) => b.id === state.currentBookId)) {
    state.currentBookId = "";
  }
  const curBook = books.find((b) => b.id === state.currentBookId) || null;
  const crumbEl = $("#bp-breadcrumb");
  if (crumbEl) {
    if (!curBook) {
      crumbEl.innerHTML = `<span class="ic-bp-crumb-current">Blueprint library</span>`;
    } else {
      const chain = bookLineage(curBook.id);
      const backTarget = chain.length > 1 ? chain[chain.length - 2].id : "";
      const parts = [
        `<button type="button" class="ic-bp-crumb-btn" data-open-book="${esc(backTarget)}" data-drop-book="${esc(backTarget)}" title="Return to parent library">←</button>`,
        `<button type="button" class="ic-bp-crumb-btn" data-open-book="" data-drop-book="">Library</button>`,
      ];
      chain.forEach((bk, idx) => {
        parts.push(`<span class="ic-muted">/</span>`);
        if (idx === chain.length - 1) {
          parts.push(`<span class="ic-bp-crumb-current">${esc(bk.name)}</span>`);
        } else {
          parts.push(`<button type="button" class="ic-bp-crumb-btn" data-open-book="${esc(bk.id)}" data-drop-book="${esc(bk.id)}">${esc(bk.name)}</button>`);
        }
      });
      crumbEl.innerHTML = parts.join("");
    }
  }

  const gridBtn = $("#bp-view-grid");
  const listBtn = $("#bp-view-list");
  if (gridBtn && listBtn) {
    const isGrid = state.bpViewMode !== "list";
    gridBtn.classList.toggle("ic-view-active", isGrid);
    listBtn.classList.toggle("ic-view-active", !isGrid);
    gridBtn.setAttribute("aria-pressed", String(isGrid));
    listBtn.setAttribute("aria-pressed", String(!isGrid));
  }

  const selId = state.selectedNodes.size === 1 ? Array.from(state.selectedNodes)[0] : "";
  const bpCompatMap = (selId && state.bpNextCompat?.selected_node_id === selId) ? state.bpNextCompat?.blueprints : null;

  // Factorio library search scope: inside a book, search ONLY that book and its nested sub-books; at root, search the entire library.
  const subScope = curBook ? _descendantBookIds(curBook.id, books) : null;
  const visibleBooks = books.filter((b) => {
    if (q) {
      if (subScope && (!subScope.has(b.parent_book_id || "") || b.id === curBook.id)) return false;
      return `${b.name} ${b.description || ""}`.toLowerCase().includes(q);
    }
    return (b.parent_book_id || "") === (state.currentBookId || "");
  });
  const visibleBps = bps.filter((bp) => {
    if (q) {
      if (subScope && !subScope.has(bp.book_id || "")) return false;
      const hay = `${bp.name} ${bp.description || ""} ${(bp.dependencies?.apps || []).join(" ")} ${(bp.steps || []).map((s) => s.label || "").join(" ")}`.toLowerCase();
      return hay.includes(q);
    }
    return (bp.book_id || "") === (state.currentBookId || "");
  });

  const footerEl = $("#bp-lib-summary");
  if (footerEl) {
    if (curBook && q) {
      footerEl.textContent = `Searching "${curBook.name}" · ${visibleBooks.length + visibleBps.length} match${visibleBooks.length + visibleBps.length === 1 ? "" : "es"}`;
    } else if (curBook) {
      const nb = visibleBooks.length;
      const np = visibleBps.length;
      footerEl.textContent = nb ? `${nb} sub-book${nb === 1 ? "" : "s"} · ${np} blueprint${np === 1 ? "" : "s"}` : `${np} blueprint${np === 1 ? "" : "s"}`;
    } else if (q) {
      footerEl.textContent = `Library search · ${visibleBooks.length + visibleBps.length} match${visibleBooks.length + visibleBps.length === 1 ? "" : "es"}`;
    } else {
      footerEl.textContent = `${books.length} book${books.length === 1 ? "" : "s"} · ${bps.length} total`;
    }
  }

  const listEl = $("#blueprint-list");
  if (!listEl) return;
  const isGrid = state.bpViewMode !== "list";
  const countBookItems = (bid) =>
    bps.filter((bp) => bp.book_id === bid).length + books.filter((b) => (b.parent_book_id || "") === bid).length;

  const html = [];
  if (isGrid) {
    html.push(`<div class="ic-bp-grid">`);
    for (const bk of visibleBooks) {
      const nItems = countBookItems(bk.id);
      const bkCount = bps.filter((bp) => bp.book_id === bk.id).length;
      const sbCount = books.filter((b) => (b.parent_book_id || "") === bk.id).length;
      const subLbl = sbCount && bkCount ? `${bkCount} bp · ${sbCount} book` : (sbCount ? `${sbCount} book${sbCount === 1 ? "" : "s"}` : (bkCount ? `${bkCount} blueprint${bkCount === 1 ? "" : "s"}` : "Empty"));
      const iconHtml = renderIconSlotGrid(bk.icons && bk.icons.length ? bk.icons : ["book"], { isBook: true });
      html.push(
        `<div class="ic-bp-tile ic-bp-tile-book" draggable="true" data-drag-book="${esc(bk.id)}" data-open-book="${esc(bk.id)}" data-drop-book="${esc(bk.id)}" title="${esc(bk.description || bk.name)} — Click to open, drag item here to file">` +
        `<div class="ic-bp-tile-actions">` +
        `<button type="button" class="ic-bp-mini-action" data-edit-book="${esc(bk.id)}" title="Edit book / icon">✎</button>` +
        `</div>` +
        iconHtml +
        `<div class="ic-bp-tile-name">${esc(bk.name)}</div>` +
        `<div class="ic-bp-tile-meta">${esc(subLbl)}</div>` +
        `</div>`
      );
    }
    for (const bp of visibleBps) {
      const c = bpCompatMap?.[bp.id];
      const tone = c ? (c.tone || (c.status === "compatible" ? "green" : c.status === "incompatible" ? "grey" : "amber")) : "";
      const compatCls = c ? ` ic-compat-${c.status}` : "";
      const compatDot = c ? `<span class="ic-compat-dot ic-dot-${tone}" aria-hidden="true"></span>` : "";
      const nSteps = (bp.steps || []).length;
      const icons = (bp.icons && bp.icons.length) ? bp.icons : inferUniqueAppIcons((bp.steps || []).map((s) => s.app_id));
      const iconHtml = renderIconSlotGrid(icons, { isBook: false });
      const tip = c ? `${c.reason} — ${bp.description || bp.name}` : (bp.description || bp.name);
      html.push(
        `<div class="ic-bp-tile ic-bp-tile-bp ic-bp-item${compatCls}" draggable="true" data-drag-bp="${esc(bp.id)}" title="${esc(tip)}">` +
        `<div class="ic-bp-tile-actions">` +
        `<button type="button" class="ic-bp-mini-action" data-inspect-bp="${esc(bp.id)}" title="Inspect / edit icons / move / duplicate">···</button>` +
        `<button type="button" class="ic-bp-mini-action" data-add-bp="${esc(bp.id)}" title="Place independent instance onto canvas">+</button>` +
        `</div>` +
        iconHtml +
        `<div class="ic-bp-tile-name">${compatDot}${esc(bp.name)}</div>` +
        `<div class="ic-bp-tile-meta">${nSteps} action${nSteps === 1 ? "" : "s"} · v${esc(bp.version || "1.0")}</div>` +
        `</div>`
      );
    }
    if (!visibleBooks.length && !visibleBps.length) {
      if (q && curBook) {
        html.push(
          `<div class="ic-muted" style="grid-column:1 / -1;padding:6px 2px;">` +
          `No matches for "${esc(q)}" inside <strong>${esc(curBook.name)}</strong>. ` +
          `<button type="button" class="ic-btn-xs" data-open-book="" style="margin-left:4px;">Search entire library</button>` +
          `</div>`
        );
      } else if (q) {
        html.push(`<div class="ic-muted" style="grid-column:1 / -1;padding:6px 2px;">No matching books or blueprints.</div>`);
      }
    }
    if (!q) {
      html.push(
        `<button type="button" class="ic-bp-tile ic-bp-tile-new" id="new-book-tile-btn" title="Create empty blueprint book">` +
        `<span style="font-size:18px;font-weight:600;line-height:1;">+</span>` +
        `<div class="ic-bp-tile-name" style="color:#52525b;">New book</div>` +
        `</button>`
      );
    }
    html.push(`</div>`);
  } else {
    html.push(`<div class="ic-bp-list">`);
    for (const bk of visibleBooks) {
      const nItems = countBookItems(bk.id);
      const iconHtml = renderIconSlotGrid(bk.icons && bk.icons.length ? bk.icons : ["book"], { isBook: true, compact: true });
      html.push(
        `<div class="ic-bp-item ic-bp-item-book" draggable="true" data-drag-book="${esc(bk.id)}" data-open-book="${esc(bk.id)}" data-drop-book="${esc(bk.id)}" title="${esc(bk.description || bk.name)}">` +
        `<div class="ic-bp-item-head">` +
        `<span class="ic-bp-item-title">${iconHtml}<span>${esc(bk.name)}</span></span>` +
        `<button type="button" class="ic-btn-xs" data-edit-book="${esc(bk.id)}" title="Edit book">Edit</button>` +
        `</div>` +
        `<div class="ic-bp-item-sub"><span>Blueprint book · ${nItems} item${nItems === 1 ? "" : "s"}</span></div>` +
        `</div>`
      );
    }
    for (const bp of visibleBps) {
      const c = bpCompatMap?.[bp.id];
      const tone = c ? (c.tone || (c.status === "compatible" ? "green" : c.status === "incompatible" ? "grey" : "amber")) : "";
      const compatCls = c ? ` ic-compat-${c.status}` : "";
      const compatDot = c ? `<span class="ic-compat-dot ic-dot-${tone}" aria-hidden="true"></span>` : "";
      const nSteps = (bp.steps || []).length;
      const icons = (bp.icons && bp.icons.length) ? bp.icons : inferUniqueAppIcons((bp.steps || []).map((s) => s.app_id));
      const iconHtml = renderIconSlotGrid(icons, { isBook: false, compact: true });
      const tip = c ? `${c.reason} — ${bp.description || bp.name}` : (bp.description || bp.name);
      html.push(
        `<div class="ic-bp-item${compatCls}" draggable="true" data-drag-bp="${esc(bp.id)}" title="${esc(tip)}">` +
        `<div class="ic-bp-item-head">` +
        `<span class="ic-bp-item-title">${iconHtml}${compatDot}<span>${esc(bp.name)}</span></span>` +
        `<span style="display:inline-flex;gap:4px;"><button type="button" class="ic-btn-xs" data-inspect-bp="${esc(bp.id)}" title="Inspect / manage blueprint">···</button><button type="button" class="ic-btn-xs" data-add-bp="${esc(bp.id)}" title="Place onto canvas">+</button></span>` +
        `</div>` +
        `<div class="ic-bp-item-sub"><span>${nSteps} action${nSteps === 1 ? "" : "s"} · v${esc(bp.version || "1.0")}</span></div>` +
        `</div>`
      );
    }
    if (!visibleBooks.length && !visibleBps.length) {
      if (q && curBook) {
        html.push(
          `<div class="ic-muted">No matches for "${esc(q)}" inside <strong>${esc(curBook.name)}</strong>. ` +
          `<button type="button" class="ic-btn-xs" data-open-book="" style="margin-left:4px;">Search entire library</button></div>`
        );
      } else {
        html.push(`<div class="ic-muted">${q ? "No matching books or blueprints." : "This blueprint book is empty. Drag blueprints here or save a new blueprint into it."}</div>`);
      }
    }
    html.push(`</div>`);
  }
  listEl.innerHTML = html.join("");
}

function renderInventory() {
  renderBlueprintInventory();
  const q = (state.actSearch ?? state.search ?? "").trim().toLowerCase();
  const selId = state.selectedNodes.size === 1 ? Array.from(state.selectedNodes)[0] : "";
  const compatApps = (selId && state.nextCompat?.selected_node_id === selId) ? state.nextCompat?.apps : null;
  const plat = state.platformFilter || "all";
  const appPlatform = (app) => (app?.platform === "ios" ? "ios" : "android");
  const onPlatform = (app) => plat === "all" || appPlatform(app) === plat;
  const origin = state.originFilter;
  const matchesAction = (app, action) => origin === "all" || actionOrigin(app, action) === origin;
  const scopedCandidate = state.selectedAppId && state.apps[state.selectedAppId] ? state.apps[state.selectedAppId] : null;
  const scopedApp = scopedCandidate && onPlatform(scopedCandidate) && matchesOrigin(scopedCandidate) ? scopedCandidate : null;
  const isBp = state.inventoryTab === "blueprints";
  const platFilter = $("#platform-filter");
  const origFilter = $("#origin-filter");
  if (platFilter) platFilter.hidden = isBp;
  if (origFilter) origFilter.hidden = isBp;
  const searchInput = $("#inv-search");
  if (searchInput) {
    const curBook = isBp ? (state.blueprintBooks || []).find((b) => b.id === state.currentBookId) : null;
    searchInput.placeholder = isBp
      ? (curBook ? `Search within ${curBook.name}...` : "Search blueprint library...")
      : (scopedApp ? `Search within ${inventoryAppName(scopedApp)}...` : plat === "ios" ? "Search iOS apps or actions..." : plat === "android" ? "Search Android apps or actions..." : "Search all apps or actions...");
    searchInput.setAttribute("aria-label", isBp ? "Search blueprint library" : "Search apps or actions");
    const tabVal = isBp ? (state.bpSearch || "") : (state.actSearch || "");
    if (searchInput.value !== tabVal) searchInput.value = tabVal;
  }
  const platformIds = state.appIds.filter((aid) => onPlatform(state.apps[aid]) && matchesOrigin(state.apps[aid]));
  const matchingApps = platformIds.filter((aid) => {
    const app = state.apps[aid];
    if (!q || aid === state.selectedAppId) return true;
    const label = inventoryAppName(app).toLowerCase();
    return label.includes(q) || app.name.toLowerCase().includes(q) ||
      app.actions.some((a) => matchesAction(app, a) && (a.label.toLowerCase().includes(q) || a.id.toLowerCase().includes(q)));
  });
  matchingApps.sort((a, b) => {
    const pa = appPlatformOf(state.apps[a]) === "ios" ? 1 : 0;
    const pb = appPlatformOf(state.apps[b]) === "ios" ? 1 : 0;
    if (pa !== pb) return pa - pb;
    return inventoryAppName(state.apps[a]).localeCompare(inventoryAppName(state.apps[b]));
  });
  for (const slot of $$("[data-plat-icon]")) slot.innerHTML = appLogo(slot.dataset.platIcon, 16);
  for (const btn of $$("#platform-filter [data-platform-filter]")) {
    const on = btn.dataset.platformFilter === plat;
    btn.classList.toggle("ic-chip-active", on);
    btn.setAttribute("aria-pressed", String(on));
  }
  const nativeOnly = Boolean(state.config?.native_distribution?.revision);
  for (const btn of $$("#origin-filter [data-origin-filter]")) {
    const on = btn.dataset.originFilter === origin;
    btn.classList.toggle("ic-chip-active", on);
    btn.setAttribute("aria-pressed", String(on));
    if (btn.dataset.originFilter === "Custom") {
      btn.classList.toggle("ic-chip-restricted", nativeOnly);
      btn.title = nativeOnly
        ? "Custom integrations require a separate research workspace (unavailable in Native-only profile)"
        : "Filter to custom third-party integrations";
    }
  }
  const originNote = $("#origin-filter-note");
  originNote.hidden = origin !== "Custom" || (!nativeOnly && platformIds.length > 0);
  originNote.textContent = originNote.hidden ? "" : nativeOnly
    ? "Custom integrations require a separate research workspace. This Native-only profile cannot activate them."
    : "No Custom integrations for the selected platforms.";
  const hostNote = $("#ios-host-note");
  if (hostNote) {
    const showHost = plat === "ios" || scopedApp?.platform === "ios";
    hostNote.hidden = !showHost;
    hostNote.textContent = showHost
      ? [scopedApp?.execution_note || state.apps[platformIds.find((aid) => state.apps[aid]?.platform === "ios")]?.execution_note || "", scopedApp?.device_note || ""].filter(Boolean).join(" ")
      : "";
  }

  $("#apps-count").textContent = String(matchingApps.length);
  const allChip = `<button type="button" class="ic-chip${!scopedApp ? " ic-chip-active" : ""}" data-select-app="" aria-pressed="${String(!scopedApp)}" title="Show or search across applications in this view">All apps</button>`;
  const appChip = (aid) => {
    const app = state.apps[aid];
    const activeCls = aid === state.selectedAppId ? " ic-chip-active" : "";
    const hasCompat = !compatApps || !state.compatibleOnly ||
      app.actions.some((a) => compatApps?.[aid]?.[a.id]?.status === "compatible");
    const dimCls = hasCompat ? "" : " ic-app-no-compat";
    const badge = origin === app.integration_class ? "" : originBadge(app.integration_class);
    return `<button type="button" class="ic-chip${activeCls}${dimCls}" data-select-app="${esc(aid)}" aria-pressed="${String(aid === state.selectedAppId)}">${appLogo(aid, 16)}<span>${esc(inventoryAppName(app))}</span>${badge}</button>`;
  };
  const appGroup = (platform, label) => {
    const apps = matchingApps.filter((aid) => appPlatformOf(state.apps[aid]) === platform);
    if (!apps.length) return "";
    return `<section class="ic-app-group" aria-label="${label} applications"><h3>${label}</h3><div class="ic-chip-pool">${apps.map(appChip).join("")}</div></section>`;
  };
  const chips = plat === "all" ? appGroup("android", "Android") + appGroup("ios", "iOS")
    : `<div class="ic-chip-pool">${matchingApps.map(appChip).join("")}</div>`;
  $("#app-chips").innerHTML = platformIds.length ? allChip + chips : "";

  let actionsList = [];
  const candidateAppIds = scopedApp ? [scopedApp.id] : platformIds;
  for (const aid of candidateAppIds) {
    const app = state.apps[aid];
    if (!app) continue;
    for (const act of app.actions) {
      if (matchesAction(app, act) && (!q || act.label.toLowerCase().includes(q) || act.id.toLowerCase().includes(q) || (!scopedApp && app.name.toLowerCase().includes(q)))) {
        actionsList.push({ appId: aid, appName: inventoryAppName(app), act });
      }
    }
  }

  const compatBtn = $("#compat-only-btn");
  if (compatBtn) {
    compatBtn.hidden = state.selectedNodes.size !== 1;
    if (state.selectedNodes.size !== 1) state.compatibleOnly = false;
    compatBtn.setAttribute("aria-pressed", String(state.compatibleOnly));
  }

  if (compatApps && state.compatibleOnly) {
    actionsList = actionsList.filter(({ appId, act }) => compatApps?.[appId]?.[act.id]?.status === "compatible");
  }

  $("#actions-count").textContent = String(actionsList.length);
  const statusSr = {
    compatible: "Compatible direct successor",
    prerequisite: "Requires navigation step or prerequisite",
    unknown: "Unverified StateGraph contract",
    incompatible: "Incompatible direct successor",
  };
  const showAppInAction = !scopedApp;
  const scopedLabel = scopedApp ? inventoryAppName(scopedApp) : "";
  const emptyMsg = state.compatibleOnly
    ? (scopedApp ? `No compatible direct successors in ${scopedLabel} — click All apps or disable Compatible only.` : "No compatible direct successors — disable Compatible only.")
    : (scopedApp && q ? `No actions matching "${q}" in ${scopedLabel} — click ${scopedLabel} or All apps to search globally.` : "No matching actions.");
  $("#action-chips").innerHTML = actionsList.map(({ appId, appName, act }) => {
    const compat = compatApps?.[appId]?.[act.id];
    const tone = compat ? (compat.tone || (compat.status === "compatible" ? "green" : compat.status === "incompatible" ? "grey" : "amber")) : "";
    const compatCls = compat ? ` ic-tone-${tone} ic-compat-${compat.status}` : "";
    const compatDot = compat ? `<span class="ic-compat-dot ic-dot-${tone}" aria-hidden="true"></span><span class="ic-sr-only">${esc(statusSr[compat.status] || "")}: </span>` : "";
    const tip = compat ? `${compat.reason} (${appName})` : `${act.description || act.label} (${appName})`;
    const appNameHtml = showAppInAction ? ` <span class="ic-muted">${esc(appName)}</span>` : "";
    return `<div class="ic-chip ic-chip-action${compatCls}" draggable="true" tabindex="0" role="button" data-drag-app="${esc(appId)}" data-drag-action="${esc(act.id)}" ` +
      `title="${esc(tip)}" aria-label="${esc(act.label)}${compat ? ` — ${compat.reason}` : ""}">${compatDot}<span class="ic-with-logo">${appLogo(appId, 16)}<span>${esc(act.label)}</span></span>${appNameHtml}${originBadge(actionOrigin(state.apps[appId], act))}</div>`;
  }).join("") || `<span class="ic-muted">${esc(emptyMsg)}</span>`;
  revealCatalogue();
}

function detectScenarioTargetMix() {
  const targetIds = new Set();
  for (const n of (state.scenario.nodes || [])) {
    if (n.device_id) targetIds.add(n.device_id);
    if (n.target_device_id) targetIds.add(n.target_device_id);
    if (n.blueprint?.role_bindings && typeof n.blueprint.role_bindings === "object") {
      for (const rb of Object.values(n.blueprint.role_bindings)) {
        if (rb) targetIds.add(rb);
      }
    }
  }
  if (!targetIds.size && state.defaultDeviceId) targetIds.add(state.defaultDeviceId);
  const targets = Array.from(targetIds).map((did) => deviceById(did)).filter(Boolean);
  const synCount = targets.filter((d) => d.is_synthetic || d.transport === "Simulated fixture").length;
  const phyCount = targets.length - synCount;
  const isMixed = targets.length > 0 && phyCount > 0 && synCount > 0;
  return { targets, synCount, phyCount, isMixed };
}

function renderRunModeControl() {
  const runBtn = $("#run-btn");
  if (!runBtn) return;
  const selCount = state.selectedNodes.size;
  if (state.runMode === "step") runBtn.textContent = "Run · Step";
  else if (state.runMode === "repeat") runBtn.textContent = `Run ×${state.repeatIterations}`;
  else if (state.runMode === "selected") runBtn.textContent = `Run · ${selCount} sel`;
  else runBtn.textContent = "Run";
  const countBadge = $("#run-selected-count");
  if (countBadge) countBadge.textContent = `${selCount} selected`;

  const mix = detectScenarioTargetMix();
  const isMixed = !state.config?.preview && mix.isMixed;
  runBtn.disabled = isMixed;
  runBtn.setAttribute("aria-disabled", String(isMixed));
  runBtn.title = isMixed
    ? "Blocked: mixed physical and synthetic devices are not permitted in one workflow."
    : "";
  for (const mb of $$("#run-mode-popover [data-run-mode]")) {
    mb.disabled = isMixed;
    mb.setAttribute("aria-disabled", String(isMixed));
  }
  const repInp = $("#run-repeat-count");
  if (repInp) repInp.disabled = isMixed;

  const noteEl = $("#run-mode-safety-note");
  if (noteEl) {
    if (state.config?.preview) {
      noteEl.textContent = "Simulation preview mode — live handset execution is disabled.";
      noteEl.classList.remove("ic-mode-note-warn");
    } else {
      noteEl.classList.toggle("ic-mode-note-warn", isMixed);
      if (isMixed) {
        noteEl.textContent = "Blocked: mixed physical and synthetic devices are not permitted in one workflow. Assign all actions to physical handsets or all to synthetic fixtures.";
      } else if (mix.targets.length && mix.synCount === mix.targets.length) {
        noteEl.textContent = "Simulation mode — targeted devices are synthetic fixtures; no physical handset actions will run.";
      } else {
        noteEl.textContent = "Physical execution — runs real actions on connected handset(s) and records ground-truth artefacts.";
      }
    }
  }
}

function syncStopButtonVisibility() {
  const cancelBtn = $("#cancel-btn");
  if (!cancelBtn) return;
  const activeSt = state.activeRun?.state || "";
  const isActivelyRunning = Boolean(state.activeRunId && ["running", "cancelling"].includes(activeSt));
  const overlayShown = Boolean(state.activeRun && !$("#run-overlay-pill")?.hidden);
  cancelBtn.textContent = activeSt === "cancelling" ? "Stopping…" : "Stop";
  cancelBtn.disabled = activeSt === "cancelling";
  // Prefer single Stop control in the floating execution overlay when visible; expose toolbar Stop only if overlay is closed.
  cancelBtn.hidden = !isActivelyRunning || overlayShown;
}

function renderStatusIndicators() {
  renderRunModeControl();
  syncStopButtonVisibility();
  const pill = $("#status-pill");
  const v = state.lastValidation;
  const lt = state.activeTest || v?.latest_test || state.scenario.latest_test;
  const activeRunSt = state.activeRun?.state || "";
  const isRunningScenario = Boolean(state.activeRun && ["running", "cancelling"].includes(activeRunSt));
  const isHistoricalRun = isRunHistoricalAgainstCanvas(state.activeRun);
  const runRejected = Boolean(state.activeRun && !isHistoricalRun && (state.activeRun.review_status === "contradicted" || Number(state.activeRun.review_counts?.contradicted || 0) > 0));
  if (!state.scenario.nodes.length) {
    pill.hidden = true;
    renderSuggestionBar();
    renderTestStepper();
    return;
  }
  pill.hidden = false;
  if (isRunningScenario) {
    pill.textContent = activeRunSt === "cancelling" ? "Stopping execution…" : "Execution active";
    pill.title = "Scenario passed preflight admission and is actively executing — click to open the Execution Inspector";
    pill.className = "ic-pill ic-status-pill ic-st-running";
  } else if (!v) {
    pill.textContent = "Checking…";
    pill.title = "Running authoring validation checks";
    pill.className = "ic-pill ic-status-pill";
  } else if (!v.logical_valid) {
    const nErr = (v.layers?.semantic?.errors?.length || 0) + (v.layers?.configuration?.errors?.length || 0);
    pill.textContent = `${nErr} issue(s) · Fix`;
    pill.title = "Authoring or configuration errors must be fixed before execution";
    pill.className = "ic-pill ic-status-pill ic-st-failed";
  } else if (v.verification_status === "rejected" || v.verification_status === "contradicted" || runRejected) {
    pill.textContent = "Review rejected";
    pill.title = "Practitioner review rejected one or more observed activities — authoring validity is separate from verification";
    pill.className = "ic-pill ic-status-pill ic-st-failed";
  } else if (lt?.status === "failed" || v.execution_status === "failed") {
    pill.textContent = "Run failed";
    pill.title = "Latest execution reported a failure — click to inspect checks";
    pill.className = "ic-pill ic-status-pill ic-st-failed";
  } else if (lt?.stale || v.verification_status === "stale_test") {
    pill.textContent = "Stale since edit";
    pill.title = "Scenario changed after the previous execution";
    pill.className = "ic-pill ic-status-pill ic-st-stale";
  } else if (v.verification_status === "verified_passed") {
    pill.textContent = `Verified (r${state.scenario.revision || 1})`;
    pill.title = "Execution independently verified against recorded ground-truth evidence";
    pill.className = "ic-pill ic-status-pill ic-st-verified-pill";
  } else if (v.verification_status === "confirmed_passed") {
    pill.textContent = `Confirmed (r${state.scenario.revision || 1})`;
    pill.title = "All reviewable steps practitioner-confirmed (authoring valid; not independent forensic verification)";
    pill.className = "ic-pill ic-status-pill ic-st-tested";
  } else if (v.verification_status === "returned_unconfirmed" || (v.verification_status === "checks_passed" && (lt?.status === "passed" || v.execution_status === "completed"))) {
    pill.textContent = "Returned · review pending";
    pill.title = "Authoring valid; runner returned cleanly without error — awaiting practitioner review & confirmation";
    pill.className = "ic-pill ic-status-pill ic-st-returned";
  } else if (v.verification_status === "needs_review" || v.execution_status === "completed_with_review") {
    pill.textContent = "Needs review (not verified)";
    pill.title = "Execution finished with manual review or uncertain outcome checks — not an unconditional pass.";
    pill.className = "ic-pill ic-status-pill ic-st-stale";
  } else if (v.layers?.semantic?.status === "unverified") {
    pill.textContent = "Unverified state";
    pill.title = "State graph contains unverified checks";
    pill.className = "ic-pill ic-status-pill ic-st-stale";
  } else if (!v.operational_ready) {
    const anyOffline = (v.layers?.operational?.devices || []).some((d) => !d.online);
    pill.textContent = anyOffline ? "Authoring · Device offline" : "Authoring · Preflight pending";
    pill.title = "Authoring validation passed; click to view pre-execution device or version readiness checks";
    pill.className = "ic-pill ic-status-pill ic-st-stale";
  } else {
    pill.textContent = "Ready to run";
    pill.title = "All authoring, configuration, and device readiness checks passed";
    pill.className = "ic-pill ic-status-pill ic-st-validated";
  }
  renderSuggestionBar();
  renderTestStepper();
}

function renderSuggestionBar() {
  const bar = $("#suggestion-bar");
  const allSug = [
    ...(state.nextCompat?.suggestions || []),
    ...(state.lastValidation?.suggestions || []),
  ];
  const selId = state.selectedNodes.size === 1 ? Array.from(state.selectedNodes)[0] : "";
  const sug = (selId && allSug.find((s) => s.target_node_id === selId || s.before_node_id === selId)) || allSug[0];
  if (!sug) {
    bar.hidden = true;
    bar.innerHTML = "";
    return;
  }
  bar.hidden = false;
  bar.innerHTML = `<span>${esc(sug.reason)}</span>` +
    `<button type="button" id="apply-suggestion-btn" class="ic-btn-xs">+ Insert ${esc(sug.insert_label)}</button>`;
  bar.dataset.suggestion = JSON.stringify(sug);
}

function stepObservedState(result) {
  if (Object.hasOwn(result, "reported_observed_state")) return result.reported_observed_state || "Unreported";
  const states = result.diagnostics?.observed_states;
  return states?.length ? states.join(", ") : "Unreported";
}

function computeStepperElapsedText(t) {
  if (!t) return "";
  if (t.total_elapsed_ms != null && !["paused", "in_progress", "cancelling"].includes(t.status)) {
    return formatExecDuration(t.total_elapsed_ms);
  }
  const startMs = t.started_at ? Date.parse(t.started_at) : NaN;
  if (!Number.isFinite(startMs)) return "";
  const endMs = (t.ended_at && !["paused", "in_progress", "cancelling"].includes(t.status))
    ? Date.parse(t.ended_at)
    : Date.now();
  return formatExecDuration(Math.max(0, endMs - startMs));
}

function renderTestStepper() {
  const bar = $("#test-stepper");
  const t = state.activeTest;
  clearInterval(stepperElapsedTimer);
  stepperElapsedTimer = null;
  if (!t || t.status === "aborted") {
    bar.hidden = true;
    bar.innerHTML = "";
    return;
  }
  bar.hidden = false;
  const idx = t.current_step_index || 0;
  const plan = t.step_plan || [];
  const total = plan.length;
  const results = t.step_results || [];
  const nextStep = plan[idx] || null;
  const prevStep = results.length ? results[results.length - 1] : null;
  const currentActive = t.status === "in_progress" ? nextStep : null;
  const afterNext = (t.status === "in_progress" && plan[idx + 1]) ? plan[idx + 1] : null;
  const stepNum = total ? Math.min(t.status === "in_progress" ? idx + 1 : Math.max(1, results.length || 1), total) : 0;

  const stateLabel = t.status === "cancelling" ? "Stopping after active step" :
    t.status === "in_progress" ? `Executing step ${stepNum}/${total}` :
    t.status === "passed" ? `Step run finished (${results.length}/${total})` :
    t.status === "needs_review" ? `Needs review (${results.length}/${total})` :
    t.status === "failed" ? `Step ${Math.min(results.length || idx, total)}/${total} failed` :
    `Step ${Math.min(idx + 1, total)}/${total}`;

  const elapsedTxt = computeStepperElapsedText(t);
  const stageTxt = t.current_stage || prevStep?.diagnostics?.execution_stage_label || prevStep?.diagnostics?.execution_stage || "";
  const prevIcon = prevStep?.app_id ? appLogo(prevStep.app_id, 14) : "";
  const curIcon = currentActive?.app_id ? appLogo(currentActive.app_id, 14) : "";
  const nextIcon = (afterNext || nextStep)?.app_id ? appLogo((afterNext || nextStep).app_id, 14) : "";

  const prevChip = prevStep
    ? `<span class="ic-stepper-step-chip" title="Previous step (${esc(prevStep.status)})">${prevIcon}<span>Prev: ${esc(prevStep.label)} (${esc(prevStep.status === "inconclusive" ? "review" : prevStep.status)})</span></span>`
    : "";
  const curChip = currentActive
    ? `<span class="ic-stepper-step-chip ic-stepper-current">${curIcon}<span>Current: ${esc(currentActive.label)}</span></span>`
    : "";
  const upcomingStep = t.status === "in_progress" ? afterNext : (t.status === "paused" ? nextStep : null);
  const nextChip = upcomingStep
    ? `<span class="ic-stepper-step-chip">${nextIcon}<span>Next: ${esc(upcomingStep.label)}</span></span>`
    : "";

  bar.innerHTML =
    `<strong>${esc(stateLabel)}</strong>` +
    (elapsedTxt ? `<span id="test-stepper-elapsed" class="ic-muted">${esc(elapsedTxt)}</span>` : "") +
    (stageTxt ? `<span class="ic-exec-meta-tag">${esc(stageTxt)}</span>` : "") +
    prevChip + curChip + nextChip +
    (t.status === "failed" && idx < total ? `<span class="ic-muted">(${total - idx} remaining halted)</span>` : "") +
    (prevStep ? `<span class="ic-muted">Observed: ${esc(stepObservedState(prevStep))}${prevStep.operator_review_state === "awaiting_review" ? " · Awaiting review" : ""}</span>` : "") +
    (t.status === "paused" && nextStep ? `<button type="button" id="test-step-btn" class="ic-pill ic-pill-run">Next step</button>` : "") +
    (prevStep ? `<button type="button" id="test-inspect-btn" class="ic-btn-xs">Inspect</button>` : "") +
    (["paused", "in_progress", "cancelling"].includes(t.status)
      ? `<button type="button" id="test-abort-btn" class="ic-pill ic-pill-danger"${t.status === "cancelling" ? " disabled" : ""}>Stop</button>`
      : `<button type="button" id="test-close-btn" class="ic-btn-xs">Close</button>`);

  if (["paused", "in_progress", "cancelling"].includes(t.status)) {
    stepperElapsedTimer = setInterval(() => {
      const el = $("#test-stepper-elapsed");
      if (el && state.activeTest) el.textContent = computeStepperElapsedText(state.activeTest);
    }, 1000);
  }
}

async function refreshNextCompat() {
  if (state.selectedNodes.size !== 1) {
    state.nextCompat = null;
    state.bpNextCompat = null;
    renderInventory();
    renderSuggestionBar();
    return;
  }
  const nid = Array.from(state.selectedNodes)[0];
  try {
    const [actRes, bpRes] = await Promise.all([
      api("scenarios/classify-next", { scenario: state.scenario, selected_node_id: nid }),
      api("blueprints/classify", { scenario: state.scenario, selected_node_id: nid }).catch(() => null),
    ]);
    state.nextCompat = actRes;
    if (bpRes) state.bpNextCompat = bpRes;
    renderInventory();
    renderSuggestionBar();
  } catch { /* keep quiet */ }
}

function spawnBlueprintNode(bpObj, x, y, connectFromId = "") {
  if (!bpObj) return null;
  snapshotHistory();
  const nid = "bp-" + Math.random().toString(36).slice(2, 8);
  const srcNode = connectFromId ? state.scenario.nodes.find((n) => n.id === connectFromId) : null;
  const primaryDefaultDid = srcNode?.device_id || (srcNode?.blueprint?.role_bindings ? Object.values(srcNode.blueprint.role_bindings)[0] : "") || state.defaultDeviceId || "";
  const onlineOrAllDevs = [
    ...state.devices.filter((d) => d.state === "device"),
    ...state.devices.filter((d) => d.state !== "device"),
  ];
  const roleBindings = {};
  const assignedSet = new Set();
  for (let i = 0; i < (bpObj.roles || []).length; i++) {
    const role = bpObj.roles[i];
    if (i === 0 && primaryDefaultDid) {
      roleBindings[role.id] = primaryDefaultDid;
      assignedSet.add(primaryDefaultDid);
      continue;
    }
    const distinctCand = onlineOrAllDevs.find((d) => !assignedSet.has(d.id));
    const chosen = distinctCand?.id || primaryDefaultDid || onlineOrAllDevs[0]?.id || "";
    roleBindings[role.id] = chosen;
    if (chosen) assignedSet.add(chosen);
  }
  const paramValues = {};
  for (const p of (bpObj.exposed_params || [])) {
    if (p.default !== undefined && p.default !== null && String(p.default) !== "") {
      paramValues[p.name] = String(p.default);
    }
  }
  const snapCopy = structuredClone(bpObj);
  const node = {
    id: nid,
    kind: "blueprint",
    app_id: "blueprint",
    action_id: bpObj.id,
    label: bpObj.name || "Blueprint",
    device_id: Object.values(roleBindings)[0] || "",
    target_device_id: "",
    x: Math.round(x),
    y: Math.round(y),
    inputs: {},
    session_inputs: {},
    overrides: [],
    timing: { delay_before_ms: state.scenario.defaults?.delay_before_ms ?? 0, timeout_s: state.scenario.defaults?.timeout_s ?? 120 },
    preconditions: { require_app_version: state.scenario.defaults?.require_app_version ?? true, require_logged_in: false },
    assertions: { check: "manual", target: "", expected: "" },
    retry: { max_attempts: state.scenario.defaults?.max_attempts ?? 1, backoff_ms: state.scenario.defaults?.backoff_ms ?? 500 },
    on_failure: state.scenario.defaults?.on_failure || "stop",
    ground_truth: { capture_screenshot: state.scenario.defaults?.capture_screenshot ?? true, record_gtl: state.scenario.defaults?.record_gtl ?? true, tag: "" },
    advanced: {},
    blueprint: {
      blueprint_id: bpObj.id,
      version: bpObj.version || "1.0",
      revision: bpObj.revision || 1,
      content_hash: bpObj.content_hash || "",
      instance_mode: "linked",
      collapsed: true,
      expanded: false,
      repetitions: 1,
      delay_between_ms: 0,
      role_bindings: roleBindings,
      param_values: paramValues,
      pinned_snapshot: snapCopy,
    },
  };
  state.scenario.nodes.push(node);
  if (connectFromId) {
    state.scenario.edges.push({ id: "e-" + Math.random().toString(36).slice(2, 7), from: connectFromId, to: nid, condition: "always" });
  }
  state.selectedNodes = new Set([nid]);
  renderCanvas();
  playSound("interface", "place");
  scheduleValidation(40);
  void refreshNextCompat();
  return node;
}

function toggleBlueprintExpanded(nodeId) {
  const n = state.scenario.nodes.find((x) => x.id === nodeId && x.kind === "blueprint");
  if (!n || !n.blueprint) return;
  n.blueprint.expanded = !Boolean(n.blueprint.expanded);
  n.blueprint.collapsed = !n.blueprint.expanded;
  renderCanvas();
}

function expandAllBlueprints() {
  const bps = state.scenario.nodes.filter((n) => n.kind === "blueprint" && n.blueprint);
  if (!bps.length) return;
  const anyCollapsed = bps.some((n) => !n.blueprint.expanded);
  for (const n of bps) {
    n.blueprint.expanded = anyCollapsed;
    n.blueprint.collapsed = !anyCollapsed;
  }
  renderCanvas();
}

function insertSuggestedIntermediate(sug) {
  if (guardMatchingRunOverlayEdit("insert suggested step")) return;
  const target = state.scenario.nodes.find((n) => n.id === (sug.target_node_id || sug.before_node_id));
  const app = state.apps[sug.insert_app_id];
  const act = app?.actions.find((a) => a.id === sug.insert_action_id);
  if (!target || !app || !act) return;
  snapshotHistory();
  const nid = "n-" + Math.random().toString(36).slice(2, 8);
  const newNode = {
    id: nid,
    kind: "action",
    app_id: sug.insert_app_id,
    action_id: sug.insert_action_id,
    label: act.label,
    device_id: target.device_id || state.defaultDeviceId || "",
    target_device_id: target.target_device_id || "",
    x: Math.max(40, target.x - 220),
    y: target.y,
    inputs: { ...Object.fromEntries(act.fields.filter((f) => f.required && target.inputs[f.name]).map((f) => [f.name, target.inputs[f.name]])) },
    session_inputs: {},
    overrides: [],
    timing: { delay_before_ms: state.scenario.defaults?.delay_before_ms ?? 0, timeout_s: state.scenario.defaults?.timeout_s ?? 120 },
    preconditions: { require_app_version: state.scenario.defaults?.require_app_version ?? true, require_logged_in: false },
    assertions: { check: "manual", target: "", expected: "" },
    retry: { max_attempts: state.scenario.defaults?.max_attempts ?? 1, backoff_ms: state.scenario.defaults?.backoff_ms ?? 500 },
    repeat: { count: 1, delay_ms: 0 },
    on_failure: state.scenario.defaults?.on_failure || "stop",
    ground_truth: { capture_screenshot: state.scenario.defaults?.capture_screenshot ?? true, record_gtl: state.scenario.defaults?.record_gtl ?? true, tag: "" },
    advanced: {},
  };
  state.scenario.nodes.push(newNode);
  // Splice upstream edges of target through newNode
  const incEdges = state.scenario.edges.filter((e) => e.to === target.id);
  for (const e of incEdges) e.to = nid;
  state.scenario.edges.push({ id: "e-" + Math.random().toString(36).slice(2, 7), from: nid, to: target.id, condition: "always" });
  state.selectedNodes = new Set([nid]);
  renderCanvas();
  playSound("interface", "place");
  void validateCurrentScenario(true);
}

function spawnActionNode(appId, actionId, x, y, connectFromId = "") {
  const app = state.apps[appId];
  const act = app?.actions.find((a) => a.id === actionId);
  if (!app || !act) return;
  snapshotHistory();
  const nid = "n-" + Math.random().toString(36).slice(2, 8);
  const inputs = {};
  for (const f of act.fields) {
    if (f.required && f.default && f.default !== "None") inputs[f.name] = String(f.default).replace(/^['"]|['"]$/g, "");
  }
  const srcNode = connectFromId ? state.scenario.nodes.find((n) => n.id === connectFromId) : null;
  const node = {
    id: nid,
    kind: "action",
    app_id: appId,
    action_id: actionId,
    label: act.label,
    device_id: srcNode?.device_id || state.defaultDeviceId || "",
    target_device_id: "",
    x: Math.round(x),
    y: Math.round(y),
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
    advanced: {},
  };
  state.scenario.nodes.push(node);
  if (connectFromId) {
    state.scenario.edges.push({ id: "e-" + Math.random().toString(36).slice(2, 7), from: connectFromId, to: nid, condition: "always" });
  }
  state.selectedNodes = new Set([nid]);
  state.selectedEdgeId = "";
  renderCanvas();
  playSound("interface", "place");
  void validateCurrentScenario(true);
  void refreshNextCompat();
}

function spawnControlNode(kind, label) {
  toast(`${label || kind} control blocks are not supported in this experimental alpha. Use action Repeat overrides, Run ×N, or edge conditions instead.`, true);
  return;
}

function execBadgeIconSvg(key) {
  if (key === "running") {
    return `<svg class="ic-exec-st-svg ic-exec-spin-svg" viewBox="0 0 16 16" fill="none" aria-hidden="true"><circle cx="8" cy="8" r="5.5" stroke="currentColor" stroke-width="1.8" stroke-opacity="0.25"/><path d="M8 2.5a5.5 5.5 0 0 1 5.5 5.5" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>`;
  }
  if (key === "verified") {
    return `<svg class="ic-exec-st-svg" viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="M8 1.8 13 4v3.8c0 3.2-2.1 5.6-5 6.4-2.9-.8-5-3.2-5-6.4V4l5-2.2Z" stroke="currentColor" stroke-width="1.4"/><path d="M5.4 8.1 7.2 9.9 10.7 6.3" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>`;
  }
  if (key === "confirmed") {
    return `<svg class="ic-exec-st-svg" viewBox="0 0 16 16" fill="none" aria-hidden="true"><circle cx="8" cy="8" r="6" stroke="currentColor" stroke-width="1.5"/><path d="M5.2 8.2 7.1 10.1 10.9 6" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>`;
  }
  if (key === "passed" || key === "returned") {
    return `<svg class="ic-exec-st-svg" viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="M3.8 8.3 6.6 11 12.2 5" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>`;
  }
  if (key === "needs_review") {
    return `<svg class="ic-exec-st-svg" viewBox="0 0 16 16" fill="none" aria-hidden="true"><circle cx="8" cy="8" r="6" stroke="currentColor" stroke-width="1.5"/><path d="M8 4.8v3.7M8 11v.4" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg>`;
  }
  if (key === "failed" || key === "rejected") {
    return `<svg class="ic-exec-st-svg" viewBox="0 0 16 16" fill="none" aria-hidden="true"><circle cx="8" cy="8" r="6" stroke="currentColor" stroke-width="1.5"/><path d="M5.7 5.7 10.3 10.3M10.3 5.7 5.7 10.3" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/></svg>`;
  }
  if (key === "cancelled") {
    return `<svg class="ic-exec-st-svg" viewBox="0 0 16 16" fill="none" aria-hidden="true"><circle cx="8" cy="8" r="6" stroke="currentColor" stroke-width="1.5"/><rect x="5.6" y="5.6" width="4.8" height="4.8" rx="0.8" fill="currentColor"/></svg>`;
  }
  if (key === "skipped") {
    return `<svg class="ic-exec-st-svg" viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="M4.5 8h7" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg>`;
  }
  return `<svg class="ic-exec-st-svg" viewBox="0 0 16 16" fill="none" aria-hidden="true"><circle cx="8" cy="8" r="5.5" stroke="currentColor" stroke-width="1.5" stroke-dasharray="2.5 2"/></svg>`;
}

function parseActionRepetition(runNode, configuredRepeat = 1) {
  const fitCur = Number(runNode?.action_iteration);
  const fitTot = Number(runNode?.action_iteration_total);
  if (Number.isFinite(fitTot) && fitTot > 1 && Number.isFinite(fitCur) && fitCur >= 1) {
    return { current: fitCur, total: fitTot };
  }
  const outcome = String(runNode?.outcome || "");
  const m = outcome.match(/action\s+rep\s+(\d+)\s*\/\s*(\d+)/i);
  if (m) {
    return { current: Number(m[1]), total: Number(m[2]) };
  }
  return { current: 1, total: Math.max(1, Number(configuredRepeat || 1)) };
}

function bpEntryRepIndex(bpNodeId, rawId, srun) {
  const fitRep = Number(srun?.fitness?.blueprint_nodes?.[rawId]?.repetition);
  if (Number.isFinite(fitRep) && fitRep >= 1) return fitRep;
  const s = String(rawId || "");
  const pref = `${bpNodeId}__r`;
  if (s.startsWith(pref)) {
    const m = s.slice(pref.length).match(/^(\d+)__/);
    if (m) return Number(m[1]);
  }
  const mAny = s.match(/__r(\d+)__/);
  return mAny ? Number(mAny[1]) : 1;
}

function deriveExecNodeBadge(runNode) {
  const revOutcome = runNode?.review?.practitioner_review?.verification_outcome || "";
  const st = runNode?.state || "pending";
  const durMs = runNode?.timing?.total_elapsed_ms ?? runNode?.timing?.runner_duration_ms ?? null;
  const showDur = durMs !== null && durMs !== undefined && !["skipped", "pending"].includes(st);
  const durationText = showDur ? formatExecDuration(durMs) : "";
  const liveStartedAt = (st === "running" && runNode?.started_at) ? String(runNode.started_at) : "";
  const isUncertain = Boolean(
    runNode?.diagnostic_summary?.failure_classification === "uncertain_physical_effect"
    || /uncertain|unknown state/i.test(String(runNode?.diagnostic_summary?.headline || runNode?.outcome || ""))
  );
  const needsConfirmDot = Boolean(
    st === "passed" && runNode?.review?.available && !runNode?.review?.practitioner_review && !runNode?.review?.independently_verified
  );

  if (st === "running") {
    return {
      key: "running",
      label: "Running",
      pillCls: "ic-st-running",
      accentCls: "ic-exec-running",
      tooltip: "Executing — click for live details",
      durationText: durationText || "0s",
      liveStartedAt,
      needsConfirmDot: false,
    };
  }
  // Execution failure always remains Failed on canvas/inspector even if review metadata exists; never conflate with "Rejected".
  if (st === "failed") {
    return {
      key: "failed",
      label: "Failed",
      pillCls: "ic-st-failed",
      accentCls: "ic-exec-red",
      tooltip: runNode?.diagnostic_summary?.headline || runNode?.error || "Execution failed — click for diagnostics",
      durationText,
      liveStartedAt: "",
      needsConfirmDot: false,
    };
  }
  const repSum = runNode?.repetition_summary || {};
  const hasEarlierRejection = Boolean(repSum.has_earlier_rejection || repSum.has_any_rejection);
  const hasEarlierIssue = Boolean(repSum.has_earlier_failure || repSum.has_earlier_review || repSum.has_earlier_inconclusive_review);
  if (revOutcome === "contradicted" || hasEarlierRejection) {
    return {
      key: "rejected",
      label: "Rejected",
      pillCls: "ic-st-rejected",
      accentCls: "ic-exec-red",
      tooltip: revOutcome === "contradicted"
        ? "Practitioner review: intended activity did not occur"
        : "An earlier repetition was rejected by practitioner review — inspect repetition history",
      durationText,
      liveStartedAt: "",
      needsConfirmDot: false,
    };
  }
  if (hasEarlierIssue) {
    return {
      key: "needs_review",
      label: "Needs review",
      pillCls: "ic-st-needs-review",
      accentCls: "ic-exec-amber",
      tooltip: repSum.has_earlier_failure
        ? "An earlier repetition failed — inspect repetition history"
        : "An earlier repetition requires review — inspect repetition history",
      durationText,
      liveStartedAt: "",
      needsConfirmDot: false,
    };
  }
  if (runNode?.review?.independently_verified) {
    return {
      key: "verified",
      label: "Verified",
      pillCls: "ic-st-verified",
      accentCls: "ic-exec-verified",
      tooltip: "Independently verified against artefact digest",
      durationText,
      liveStartedAt: "",
      needsConfirmDot: false,
    };
  }
  if (revOutcome === "confirmed") {
    return {
      key: "confirmed",
      label: "Confirmed",
      pillCls: "ic-st-confirmed",
      accentCls: "ic-exec-green",
      tooltip: "Practitioner confirmed — not independent forensic verification",
      durationText,
      liveStartedAt: "",
      needsConfirmDot: false,
    };
  }
  if (revOutcome === "inconclusive" || st === "inconclusive") {
    return {
      key: "needs_review",
      label: "Needs review",
      pillCls: "ic-st-needs-review",
      accentCls: "ic-exec-amber",
      tooltip: isUncertain
        ? "Physical outcome uncertain — inspect captured evidence before retrying"
        : (runNode?.diagnostic_summary?.headline || "Requires practitioner review — click to inspect and confirm"),
      durationText,
      liveStartedAt: "",
      needsConfirmDot: false,
    };
  }
  if (st === "skipped" || st === "not_attempted") {
    return {
      key: "skipped",
      label: st === "not_attempted" ? "Not attempted" : "Skipped",
      pillCls: "ic-st-skipped",
      accentCls: "ic-exec-muted",
      tooltip: runNode?.diagnostic_summary?.headline || runNode?.outcome || (st === "not_attempted" ? "Not attempted" : "Skipped"),
      durationText: "",
      liveStartedAt: "",
      needsConfirmDot: false,
    };
  }
  if (st === "cancelled") {
    return {
      key: "cancelled",
      label: "Cancelled",
      pillCls: "ic-st-cancelled",
      accentCls: "ic-exec-muted",
      tooltip: runNode?.outcome || "Cancelled",
      durationText,
      liveStartedAt: "",
      needsConfirmDot: false,
    };
  }
  if (st === "passed") {
    return {
      key: "returned",
      label: "Returned",
      pillCls: "ic-st-returned",
      accentCls: "ic-exec-returned",
      tooltip: needsConfirmDot
        ? "Execution returned without error — awaiting practitioner confirmation; not independently verified"
        : "Execution checks returned — click to inspect evidence or confirm",
      durationText,
      liveStartedAt: "",
      needsConfirmDot,
    };
  }
  return {
    key: "pending",
    label: "Queued",
    pillCls: "ic-st-pending",
    accentCls: "ic-exec-muted",
    tooltip: "Queued for execution",
    durationText: "",
    liveStartedAt: "",
    needsConfirmDot: false,
  };
}

function derivePractitionerReviewSummary(runNode) {
  const rev = runNode?.review;
  const pr = rev?.practitioner_review;
  const prOutcome = pr?.verification_outcome || "";
  const reviewLabel = prOutcome === "confirmed"
    ? `Confirmed (${pr?.actor || "practitioner"})`
    : prOutcome === "contradicted"
      ? `Rejected — intended activity did not occur (${pr?.actor || "practitioner"})`
      : prOutcome === "inconclusive"
        ? `Inconclusive (${pr?.actor || "practitioner"})`
        : "Not reviewed";
  const verifyLabel = rev?.independently_verified ? "Independently verified" : "Not independently verified";
  return { reviewLabel, verifyLabel, prOutcome };
}

function computeRunElapsedText(srun) {
  if (!srun) return "";
  const isRunning = ["running", "cancelling"].includes(srun.state);
  if (!isRunning && srun.total_elapsed_ms != null) {
    return formatExecDuration(srun.total_elapsed_ms);
  }
  const startMs = srun.started_at ? Date.parse(srun.started_at) : NaN;
  if (!Number.isFinite(startMs)) return "";
  const endMs = (!isRunning && srun.ended_at) ? Date.parse(srun.ended_at) : Date.now();
  return formatExecDuration(Math.max(0, endMs - startMs));
}

function runDeviceAliasesText(srun) {
  if (!srun) return "";
  if (Array.isArray(srun.participating_devices) && srun.participating_devices.length) {
    const vals = [...new Set(srun.participating_devices.map((d) => d?.alias || d?.id).filter(Boolean))];
    if (vals.length) return vals.join(", ");
  }
  if (Array.isArray(srun.device_labels) && srun.device_labels.length) {
    return [...new Set(srun.device_labels.filter(Boolean))].join(", ");
  }
  const seen = new Set();
  const labels = [];
  for (const rn of Object.values(srun.nodes || {})) {
    const did = rn?.device_id;
    if (!did || seen.has(did)) continue;
    seen.add(did);
    const snapAlias = rn?.device_label_snapshot || rn?.configuration_snapshot?.device_alias;
    const mapped = (srun.device_labels && typeof srun.device_labels === "object") ? srun.device_labels[did] : "";
    labels.push(snapAlias || mapped || deviceById(did)?.alias || did);
  }
  if (labels.length) return [...new Set(labels)].join(", ");
  if (srun.device_labels && typeof srun.device_labels === "object") {
    const vals = [...new Set(Object.values(srun.device_labels).filter(Boolean))];
    if (vals.length) return vals.join(", ");
  }
  if (typeof srun.device_labels === "string" && srun.device_labels.trim()) {
    return srun.device_labels.trim();
  }
  return "";
}

function isRunHistoricalAgainstCanvas(srun) {
  if (!srun) return false;
  const sameScenario = !srun.scenario_id || !state.scenario.id || srun.scenario_id === state.scenario.id;
  if (!sameScenario) return true;
  if (srun.scenario_id && !state.scenario.id) return true;
  const runRev = srun.scenario_revision != null ? Number(srun.scenario_revision) : null;
  const curDraftRev = state.scenario.revision != null
    ? Number(state.scenario.revision)
    : (srun.scenario_current_revision != null ? Number(srun.scenario_current_revision) : null);
  if (srun.id && srun.id === state.activeRunId && ["running", "cancelling"].includes(srun.state)) {
    return isScenarioDirty();
  }
  if (runRev != null && curDraftRev != null && runRev !== curDraftRev) {
    return true;
  }
  return srun.id === state.activeRun?.id && isScenarioDirty();
}

function humanNodeLabelFromRun(srun, nodeId) {
  const meta = srun?.node_meta?.[nodeId];
  if (meta) {
    if (meta.blueprint_label && meta.label && meta.blueprint_label !== meta.label) {
      return `${meta.blueprint_label} → ${meta.label}`;
    }
    if (meta.label) return meta.label;
  }
  const rn = srun?.nodes?.[nodeId];
  if (rn?.diagnostic_summary?.action_label) return rn.diagnostic_summary.action_label;
  return state.scenario.nodes.find((n) => n.id === nodeId)?.label || nodeId;
}

function positionRunOverlayPill() {
  const pill = $("#run-overlay-pill");
  const vp = $("#canvas-viewport");
  if (!pill || pill.hidden || !vp) return;
  const topBar = $(".ic-top-controls");
  const vpRect = vp.getBoundingClientRect();
  let top = 62;
  if (topBar) {
    const tbRect = topBar.getBoundingClientRect();
    if (tbRect.height > 0) {
      top = Math.max(58, Math.round(tbRect.bottom - vpRect.top + 8));
    }
  }
  pill.style.top = `${top}px`;
}

function dismissExecutionOverlay() {
  clearInterval(overlayElapsedTimer);
  overlayElapsedTimer = null;
  const wasRunning = ["running", "cancelling"].includes(state.activeRun?.state || "");
  if (state.activeRun?.id) state.lastRunId = state.activeRun.id;
  state.activeRun = null;
  state.bpActiveRep = {};
  if (!wasRunning) {
    state.activeRunId = "";
  }
  closeExecNodePopover();
  renderCanvas();
}

function formatRunActiveStageLabel(srun) {
  const curId = srun?.current_node_id;
  if (!curId) return "";
  const rn = srun.nodes?.[curId];
  const rawStage = String(srun.current_stage || rn?.diagnostic_summary?.execution_stage_label || "");
  const m = rawStage.match(/Executing\s+iter\s+(\d+)\s*\/\s*(\d+),\s*action\s+rep\s+(\d+)\s*\/\s*(\d+)(?:,\s*attempt\s+(\d+)\s*\/\s*(\d+))?/i);
  if (m) {
    const parts = [];
    if (Number(m[4]) > 1) parts.push(`Rep ${m[3]}/${m[4]}`);
    if (Number(m[6] || 1) > 1) parts.push(`Attempt ${m[5]}/${m[6]}`);
    return parts.length ? parts.join(" · ") : "Executing";
  }
  return rawStage;
}

function renderRunOverlayPill() {
  const pill = $("#run-overlay-pill");
  if (!pill) return;
  clearInterval(overlayElapsedTimer);
  overlayElapsedTimer = null;
  const srun = state.activeRun;
  if (!srun) {
    pill.hidden = true;
    pill.innerHTML = "";
    syncStopButtonVisibility();
    return;
  }
  pill.hidden = false;
  syncStopButtonVisibility();
  const st = srun.state || "running";
  const isRunning = ["running", "cancelling"].includes(st);

  const elapsedTxt = computeRunElapsedText(srun);
  const devChipsHtml = (Array.isArray(srun.participating_devices) && srun.participating_devices.length)
    ? `<span class="ic-run-dev-row">${srun.participating_devices.map((d) => {
        const col = deviceById(d?.id)?.color || "#94a3b8";
        return `<span class="ic-run-dev-chip"><span class="ic-dot" style="background-color:${esc(col)}"></span>${esc(d?.alias || d?.id || "")}</span>`;
      }).join(" ")}</span>`
    : (runDeviceAliasesText(srun) ? `<span class="ic-run-dev-chip">${esc(runDeviceAliasesText(srun))}</span>` : "");

  let activeStepHtml = "";
  let scenIterHtml = "";
  if (Number(srun.iterations_requested || 1) > 1) {
    const rawStage = String(srun.current_stage || srun.nodes?.[srun.current_node_id]?.outcome || "");
    const im = rawStage.match(/iter\s+(\d+)\s*\/\s*(\d+)/i);
    const curIter = im ? Number(im[1]) : Number(srun.iterations_completed || 1);
    const totIter = Number(srun.iterations_requested);
    scenIterHtml = `<span class="ic-run-iter-chip" title="Scenario repeat iteration">Iter ${Math.min(totIter, Math.max(1, curIter))}/${totIter}</span>`;
  }
  if (isRunning && srun.current_node_id) {
    const curName = humanNodeLabelFromRun(srun, srun.current_node_id);
    const curMeta = srun.node_meta?.[srun.current_node_id];
    const stageTxt = formatRunActiveStageLabel(srun);
    const appIco = curMeta?.app_id ? appLogo(curMeta.app_id, 14) : "";
    activeStepHtml = `<span class="ic-run-step-micro">${appIco}<span>${esc(curName)}${stageTxt ? ` (${esc(stageTxt)})` : ""}</span></span>`;
  }

  // Mutually exclusive ordered classification across planned actions (never double-count confirmations vs returned)
  const nodesMap = srun.nodes || {};
  const orderedIds = (Array.isArray(srun.ordered_node_ids) && srun.ordered_node_ids.length)
    ? srun.ordered_node_ids.filter((id) => Boolean(nodesMap[id]))
    : Object.keys(nodesMap);
  const extraIds = Object.keys(nodesMap).filter((id) => !orderedIds.includes(id));
  const allOrderedIds = [...orderedIds, ...extraIds];
  const plannedTotal = Math.max(Number(srun.planned_total ?? 0), allOrderedIds.length);

  let returnedCnt = 0;
  let verifiedCnt = 0;
  let confirmedCnt = 0;
  let rejectedCnt = 0;
  let reviewCnt = 0;
  let failedCnt = 0;
  let skippedCnt = 0;
  let cancelledCnt = 0;
  let doneCnt = 0;
  const segItems = [];

  for (const nid of allOrderedIds) {
    const rn = nodesMap[nid];
    const ex = deriveExecNodeBadge(rn);
    const lbl = humanNodeLabelFromRun(srun, nid);
    segItems.push({ nid, key: ex.key, label: ex.label, nodeLabel: lbl });
    if (["verified", "confirmed", "rejected", "failed", "needs_review", "returned", "passed", "skipped", "cancelled"].includes(ex.key)) {
      doneCnt += 1;
    }
    if (ex.key === "verified") verifiedCnt += 1;
    else if (ex.key === "confirmed") confirmedCnt += 1;
    else if (ex.key === "rejected") rejectedCnt += 1;
    else if (ex.key === "failed") failedCnt += 1;
    else if (ex.key === "needs_review") reviewCnt += 1;
    else if (ex.key === "returned" || ex.key === "passed") returnedCnt += 1;
    else if (ex.key === "cancelled") cancelledCnt += 1;
    else if (ex.key === "skipped") skippedCnt += 1;
  }
  const remainingCnt = Math.max(0, plannedTotal - doneCnt);
  const hasRejected = !isRunning && (srun.review_status === "contradicted" || rejectedCnt > 0 || Number(srun.review_counts?.contradicted || 0) > 0);
  const allVerified = !isRunning && st === "completed" && !hasRejected && plannedTotal > 0 && verifiedCnt === plannedTotal;
  const allConfirmed = !isRunning && st === "completed" && !hasRejected && plannedTotal > 0 && (confirmedCnt + verifiedCnt) === plannedTotal;
  const dotCls = isRunning ? "ic-run-dot-running"
    : (st === "failed" || hasRejected) ? "ic-run-dot-failed"
    : allVerified ? "ic-run-dot-verified"
    : allConfirmed ? "ic-run-dot-passed"
    : st === "completed" ? "ic-run-dot-returned"
    : "ic-run-dot-review";
  const headline = st === "running" ? "Execution running…"
    : st === "cancelling" ? "Stopping execution…"
    : st === "failed" ? "Execution failed"
    : hasRejected ? "Execution finished · review rejected"
    : st === "cancelled" ? "Execution cancelled"
    : allVerified ? "Execution verified"
    : allConfirmed ? "Execution confirmed"
    : "Execution finished";

  const countPills = [];
  if (isRunning) {
    countPills.push(`<span class="ic-run-cnt">${doneCnt}/${plannedTotal} · ${remainingCnt} remaining</span>`);
    if (returnedCnt) countPills.push(`<span class="ic-run-cnt ic-run-cnt-returned" title="Runner returned without error; awaiting practitioner confirmation">${returnedCnt} returned</span>`);
    if (verifiedCnt) countPills.push(`<span class="ic-run-cnt ic-run-cnt-verified" title="Independently verified">${verifiedCnt} verified</span>`);
    if (confirmedCnt) countPills.push(`<span class="ic-run-cnt ic-run-cnt-confirmed" title="Practitioner confirmed">${confirmedCnt} confirmed</span>`);
    if (reviewCnt) countPills.push(`<span class="ic-run-cnt ic-run-cnt-review">${reviewCnt} review</span>`);
    if (failedCnt) countPills.push(`<span class="ic-run-cnt ic-run-cnt-failed">${failedCnt} failed</span>`);
  } else {
    if (verifiedCnt) countPills.push(`<span class="ic-run-cnt ic-run-cnt-verified" title="Independently verified against artefact digest">${verifiedCnt} verified</span>`);
    if (confirmedCnt) countPills.push(`<span class="ic-run-cnt ic-run-cnt-confirmed" title="Practitioner confirmed observed activity (not independent verification)">${confirmedCnt} confirmed</span>`);
    if (returnedCnt) countPills.push(`<span class="ic-run-cnt ic-run-cnt-returned" title="Runner returned without error; practitioner confirmation &amp; independent verification separate">${returnedCnt} returned</span>`);
    if (reviewCnt) countPills.push(`<span class="ic-run-cnt ic-run-cnt-review">${reviewCnt} review</span>`);
    if (rejectedCnt) countPills.push(`<span class="ic-run-cnt ic-run-cnt-rejected">${rejectedCnt} rejected</span>`);
    if (failedCnt) countPills.push(`<span class="ic-run-cnt ic-run-cnt-failed">${failedCnt} failed</span>`);
    if (skippedCnt && cancelledCnt) {
      countPills.push(`<span class="ic-run-cnt ic-run-cnt-skipped">${skippedCnt} skipped</span>`);
      countPills.push(`<span class="ic-run-cnt ic-run-cnt-skipped">${cancelledCnt} cancelled</span>`);
    } else if (cancelledCnt) {
      countPills.push(`<span class="ic-run-cnt ic-run-cnt-skipped" title="Stopped before or during dispatch">${cancelledCnt} skipped (cancelled)</span>`);
    } else if (skippedCnt) {
      countPills.push(`<span class="ic-run-cnt ic-run-cnt-skipped">${skippedCnt} skipped</span>`);
    }
    if (remainingCnt) countPills.push(`<span class="ic-run-cnt ic-run-cnt-skipped">${remainingCnt} remaining</span>`);
    if (!countPills.length) countPills.push(`<span class="ic-run-cnt">${doneCnt}/${plannedTotal}</span>`);
  }

  const curDraftRev = state.scenario.revision ?? srun.scenario_current_revision ?? srun.scenario_revision ?? 1;
  const runRev = srun.scenario_revision ?? 1;
  const isHistorical = isRunHistoricalAgainstCanvas(srun);
  const differentScenario = Boolean(srun.scenario_id && (!state.scenario.id || srun.scenario_id !== state.scenario.id));
  const technicalTitle = differentScenario
    ? `Historical run from another scenario (saved revision r${runRev})`
    : (Number(curDraftRev) === 0
      ? `Historical run from saved revision r${runRev} (canvas currently holds an unsaved draft)`
      : `Historical run from saved revision r${runRev} (current canvas revision r${curDraftRev}${isScenarioDirty() ? ", edited" : ""})`);
  const histShort = differentScenario
    ? "Previous run · different scenario"
    : (Number(curDraftRev) === 0
      ? "Previous run · unsaved canvas draft"
      : (isScenarioDirty() && Number(runRev) === Number(curDraftRev)
        ? "Previous run · canvas edited since"
        : "Previous run · earlier saved version"));
  const histBadge = isHistorical
    ? `<span class="ic-run-hist-tag" title="${esc(technicalTitle)}">${esc(histShort)}</span>`
    : "";
  const isSim = Boolean(srun.is_synthetic_simulation || srun.execution_channel === "synthetic" || srun.fitness?.is_synthetic_simulation);
  const simBadge = isSim
    ? `<span class="ic-sim-chip" title="Deterministic synthetic simulation run — no physical handset actions dispatched">Synthetic simulation</span>`
    : "";

  const subItems = [
    elapsedTxt ? `<span id="run-overlay-elapsed">${esc(elapsedTxt)}</span>` : "",
    devChipsHtml,
    activeStepHtml,
  ].filter(Boolean);

  const trackHtml = segItems.length
    ? `<div class="ic-run-progress-track" role="img" aria-label="Execution progress: ${doneCnt} of ${plannedTotal} processed">${segItems.map((seg) =>
        `<span class="ic-run-seg ic-run-seg-${esc(seg.key)}" title="${esc(`${seg.nodeLabel}: ${seg.label}`)}"></span>`
      ).join("")}</div>`
    : "";

  pill.innerHTML =
    `<div class="ic-run-overlay-row">` +
      `<div class="ic-run-overlay-main">` +
        `<span class="ic-run-dot ${dotCls}" aria-hidden="true"></span>` +
        `<div class="ic-run-overlay-copy">` +
          `<div class="ic-run-overlay-headline"><span>${esc(headline)}</span>${scenIterHtml}${simBadge}${histBadge}</div>` +
          (subItems.length ? `<div class="ic-run-overlay-sub">${subItems.join(" · ")}</div>` : "") +
        `</div>` +
      `</div>` +
      `<div class="ic-run-counts">${countPills.join(" ")}</div>` +
      `<div class="ic-run-overlay-actions">` +
        `<button type="button" id="run-overlay-inspect-btn" class="ic-pill ic-pill-run">Inspect run</button>` +
        (isRunning
          ? `<button type="button" id="run-overlay-stop-btn" class="ic-pill ic-pill-danger"${st === "cancelling" ? " disabled" : ""}>${st === "cancelling" ? "Stopping…" : "Stop"}</button>`
          : `<button type="button" id="run-overlay-edit-btn" class="ic-pill ic-run-edit-btn" title="Dismiss execution overlay and return to authoring canvas">Edit canvas</button>` +
            `<button type="button" id="run-overlay-close-btn" class="ic-mini-btn" aria-label="Dismiss execution overlay" title="Dismiss">✕</button>`) +
      `</div>` +
    `</div>` +
    trackHtml;

  positionRunOverlayPill();
  if (isRunning) {
    overlayElapsedTimer = setInterval(() => {
      const el = $("#run-overlay-elapsed");
      if (el && state.activeRun) el.textContent = computeRunElapsedText(state.activeRun);
      const now = Date.now();
      for (const span of $$("[data-live-started-at]")) {
        const ts = Date.parse(span.dataset.liveStartedAt || "");
        if (Number.isFinite(ts)) span.textContent = formatExecDuration(Math.max(0, now - ts));
      }
    }, 1000);
  }
}

function closeExecNodePopover() {
  state.execPopoverNodeId = "";
  const pop = $("#exec-node-popover");
  if (pop) {
    pop.hidden = true;
    pop.innerHTML = "";
  }
}

function positionExecNodePopover(anchorEl, nodeId) {
  const pop = $("#exec-node-popover");
  const vp = $("#canvas-viewport");
  if (!pop || !vp) return;
  const vpRect = vp.getBoundingClientRect();
  const topBar = $(".ic-top-controls");
  const pill = $("#run-overlay-pill");
  let minTop = 64;
  if (topBar) minTop = Math.max(minTop, Math.round(topBar.getBoundingClientRect().bottom - vpRect.top + 8));
  if (pill && !pill.hidden) minTop = Math.max(minTop, Math.round(pill.getBoundingClientRect().bottom - vpRect.top + 8));

  const targetEl = anchorEl ||
    $(`[data-inspect-exec-node="${CSS.escape(nodeId)}"]`) ||
    $(`.ic-node[data-node-id="${CSS.escape(nodeId.split("__")[0])}"]`);
  const popW = Math.min(440, Math.max(280, vpRect.width - 24));
  pop.style.width = `${popW}px`;
  const popH = Math.min(vpRect.height - minTop - 16, pop.offsetHeight || 360);

  let left = Math.max(12, Math.round((vpRect.width - popW) / 2));
  let top = minTop;
  if (targetEl) {
    const aRect = targetEl.getBoundingClientRect();
    const relRight = aRect.right - vpRect.left;
    const relLeft = aRect.left - vpRect.left;
    const relTop = aRect.top - vpRect.top;
    const relBottom = aRect.bottom - vpRect.top;
    if (vpRect.width - relRight >= popW + 18) {
      left = relRight + 10;
      top = relTop - 8;
    } else if (relLeft >= popW + 18) {
      left = relLeft - popW - 10;
      top = relTop - 8;
    } else {
      left = relLeft;
      top = relBottom + 8;
      if (top + popH > vpRect.height - 14 && relTop - popH - 10 >= minTop) {
        top = relTop - popH - 10;
      }
    }
  }
  const finalLeft = Math.round(Math.max(12, Math.min(vpRect.width - popW - 12, left)));
  const finalTop = Math.round(Math.max(minTop, Math.min(vpRect.height - Math.min(popH, 260) - 14, top)));
  pop.style.left = `${finalLeft}px`;
  pop.style.top = `${finalTop}px`;
  pop.style.right = "auto";
  pop.style.maxHeight = `${Math.max(200, Math.min(540, Math.round(vpRect.height - finalTop - 48)))}px`;
}

function collectNodeEvidence(runNode, diagSummary, legacyDiag) {
  const out = [];
  const seen = new Set();
  const pushItem = (kind, label, url, downloadUrl = "") => {
    const cleanUrl = safeCaptureUrl(url);
    if (!cleanUrl || seen.has(cleanUrl)) return;
    seen.add(cleanUrl);
    out.push({
      kind: String(kind || "artifact"),
      label: label || "Artefact",
      url: cleanUrl,
      download_url: captureDownloadUrl(cleanUrl, downloadUrl),
    });
  };
  if (Array.isArray(diagSummary?.evidence)) {
    for (const ev of diagSummary.evidence) {
      pushItem(ev?.kind, ev?.label, ev?.url, ev?.download_url);
    }
  }
  pushItem("screenshot", "Screenshot", legacyDiag?.screenshot_url);
  pushItem("ui_hierarchy", "UI hierarchy", legacyDiag?.ui_hierarchy_url);
  pushItem("gtl", "GTL", legacyDiag?.gtl_log_url);
  return out;
}

function renderEvidenceBarHtml(evidenceItems, scopeId) {
  if (!evidenceItems.length) return "";
  const links = evidenceItems.map((ev, idx) =>
    `<span class="ic-exec-ev-pair">` +
    `<button type="button" class="ic-btn-xs" data-exec-preview="${esc(scopeId)}" data-ev-idx="${idx}">${esc(ev.label)}</button>` +
    (ev.download_url ? `<a class="ic-btn-xs" href="${esc(ev.download_url)}" download title="Download original ${esc(ev.label)}">↓</a>` : "") +
    `</span>`
  ).join(" ");
  return `<div class="ic-exec-evidence-bar">${links}</div><div id="exec-preview-${esc(scopeId)}" class="ic-exec-preview" hidden></div>`;
}

async function showEvidencePreview(containerEl, ev) {
  if (!containerEl || !ev) return;
  const currentlySame = !containerEl.hidden && containerEl.dataset.activeUrl === ev.url;
  if (currentlySame) {
    containerEl.hidden = true;
    containerEl.innerHTML = "";
    delete containerEl.dataset.activeUrl;
    return;
  }
  containerEl.dataset.activeUrl = ev.url;
  containerEl.hidden = false;
  const headHtml = `<div class="ic-exec-preview-head"><strong>${esc(ev.label)}</strong>` +
    `<span style="display:inline-flex;gap:6px;">` +
    `<a href="${esc(ev.url)}" target="_blank" rel="noopener">Open full tab</a>` +
    (ev.download_url ? `<a href="${esc(ev.download_url)}" download>Download</a>` : "") +
    `</span></div>`;

  if (ev.kind === "screenshot") {
    containerEl.innerHTML = `${headHtml}<img class="ic-exec-preview-img" src="${esc(ev.url)}" alt="${esc(ev.label)}">`;
    return;
  }
  containerEl.innerHTML = `${headHtml}<div class="ic-muted">Loading ${esc(ev.label)}…</div>`;
  try {
    const resp = await fetch(ev.url);
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const txt = await resp.text();
    const pre = document.createElement("pre");
    pre.className = "ic-log-pre ic-exec-preview-pre";
    pre.textContent = txt.length > 40000 ? `${txt.slice(0, 40000)}\n… (truncated; open full tab or download for complete bytes)` : txt;
    containerEl.innerHTML = headHtml;
    containerEl.append(pre);
  } catch (err) {
    containerEl.innerHTML = `${headHtml}<div class="ic-muted">Unable to load inline preview: ${esc(err.message)}</div>`;
  }
}

function formatTimestampSource(src) {
  if (!src || src === "unavailable") return "Not recorded";
  if (src === "host_utc") return "Host workstation clock (UTC)";
  if (src === "host_filesystem_mtime") return "File modification time (host filesystem)";
  if (src === "native_puma_utc") return "Native PUMA recorded timestamp";
  if (src === "device_reported_utc") return "Device-reported clock";
  return String(src);
}

function formatPractitionerTimestamp(isoStr, timeZone = "UTC") {
  const raw = String(isoStr || "").trim();
  if (!raw) return "Not recorded";
  const d = new Date(raw);
  if (Number.isNaN(d.getTime())) return raw;
  try {
    const dtf = new Intl.DateTimeFormat("en-GB", {
      timeZone: timeZone || "UTC",
      day: "2-digit",
      month: "2-digit",
      year: "numeric",
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
      hourCycle: "h23",
      timeZoneName: "short",
    });
    const parts = {};
    for (const p of dtf.formatToParts(d)) {
      parts[p.type] = p.value;
    }
    const tzName = parts.timeZoneName || (timeZone === "UTC" ? "UTC" : timeZone);
    return `${parts.day}/${parts.month}/${parts.year} ${parts.hour}:${parts.minute}:${parts.second} ${tzName}`;
  } catch {
    const pad = (n) => String(n).padStart(2, "0");
    return `${pad(d.getUTCDate())}/${pad(d.getUTCMonth() + 1)}/${d.getUTCFullYear()} ${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())}:${pad(d.getUTCSeconds())} UTC`;
  }
}

function formatIsoUtcTimestamp(isoStr) {
  return formatPractitionerTimestamp(isoStr, "UTC");
}

if (typeof window !== "undefined") {
  window.__pumaFormatPractitionerTimestamp = formatPractitionerTimestamp;
}

function renderTimingGridHtml(timing, legacyDiag, node = null) {
  const t = timing || {};
  const startedAt = t.started_at || node?.started_at || "";
  const endedAt = t.ended_at || node?.ended_at || "";
  const totalMs = t.total_elapsed_ms ?? legacyDiag?.duration_ms ?? null;
  const shotAt = t.screenshot_captured_at || "";
  const shotProv = t.screenshot_timestamp_provenance_label || formatTimestampSource(t.screenshot_timestamp_provenance);
  const shotDisplay = shotAt
    ? `${formatPractitionerTimestamp(shotAt, "UTC")} (${shotProv})`
    : "Not recorded";

  const rows = [
    ["Execution started", formatPractitionerTimestamp(startedAt, "UTC"), startedAt],
    ["Runner return / ended", formatPractitionerTimestamp(endedAt, "UTC"), endedAt],
    ["Duration", formatTimingOrNotRecorded(totalMs), ""],
    ["Runner duration", formatTimingOrNotRecorded(t.runner_duration_ms), ""],
    ["Screenshot captured", shotDisplay, shotAt],
  ];
  if (t.native_puma_started_at || t.native_puma_ended_at) {
    const nativeVal = t.native_puma_started_at && t.native_puma_ended_at && t.native_puma_started_at !== t.native_puma_ended_at
      ? `${formatPractitionerTimestamp(t.native_puma_started_at, "UTC")} -> ${formatPractitionerTimestamp(t.native_puma_ended_at, "UTC")}`
      : formatPractitionerTimestamp(t.native_puma_started_at || t.native_puma_ended_at, "UTC");
    rows.push(["Native PUMA timestamp", `${nativeVal} (Native PUMA recorded timestamp)`, t.native_puma_started_at || t.native_puma_ended_at]);
  }
  if (t.device_reported_at) {
    rows.push(["Device-reported time", `${formatPractitionerTimestamp(t.device_reported_at, "UTC")} (Device-reported clock)`, t.device_reported_at]);
  }
  const otherArts = (Array.isArray(t.artifact_timestamps) ? t.artifact_timestamps : [])
    .filter((a) => a && a.kind !== "Screenshot" && a.captured_at);
  for (const art of otherArts.slice(0, 4)) {
    const provLbl = art.provenance_label || formatTimestampSource(art.provenance);
    rows.push([`Artefact (${art.name})`, `${formatPractitionerTimestamp(art.captured_at, "UTC")} (${provLbl})`, art.captured_at]);
  }
  rows.push(["Clock provenance", t.timestamp_source_label || formatTimestampSource(t.timestamp_source), ""]);
  if (t.attempt_id || t.run_id) {
    const refParts = [t.run_id ? `Run ${t.run_id}` : "", t.attempt_id ? `Attempt ${t.attempt_id}` : ""].filter(Boolean);
    rows.push(["Correlation ref", refParts.join(" · "), ""]);
  }
  return `<div class="ic-exec-timing-grid">${rows.map(([k, v, rawIso]) =>
    `<div class="ic-exec-timing-item"${rawIso ? ` title="ISO 8601 UTC: ${esc(rawIso)}"` : ""}><span>${esc(k)}</span><span>${esc(v)}</span></div>`
  ).join("")}</div>`;
}

function buildConciseDiagnosticText({
  actionLabel, appName, statusLabel, execStatusLabel, reviewSummary,
  durationText, headline, activityStartedText = "", metaBits = [],
  knownIssue = null, guidance = null, timing = null, legacyDiag = null, errorSummary = "",
  isSynthetic = false, intendedActivity = null,
}) {
  const lines = [];
  const execLbl = execStatusLabel || statusLabel || "Recorded";
  lines.push(`${actionLabel || "Action"}${appName ? ` · ${appName}` : ""} [${execLbl}${durationText ? ` · ${durationText}` : ""}]`);
  if (intendedActivity?.available && intendedActivity.summary) {
    lines.push(`Intended activity: ${intendedActivity.summary}`);
    if (intendedActivity.scenario_revision != null) {
      lines.push(`Inherited from executed scenario revision r${intendedActivity.scenario_revision}`);
    }
    if (Array.isArray(intendedActivity.parameter_resolutions) && intendedActivity.parameter_resolutions.length) {
      for (const pr of intendedActivity.parameter_resolutions) {
        lines.push(`- ${pr.label || pr.field}: planned ${pr.planned} -> resolved ${pr.resolved}`);
      }
    }
  } else if (intendedActivity && intendedActivity.available === false) {
    lines.push(`Intended activity: ${intendedActivity.unavailable_reason || "Intended activity details are unavailable for this historical execution."}`);
  }
  if (isSynthetic) lines.push("Execution channel: Synthetic simulation (no physical device actions dispatched)");
  if (headline) lines.push(`Outcome: ${headline}`);
  if (activityStartedText) lines.push(`Activity started: ${activityStartedText}`);
  if (reviewSummary) {
    lines.push(`Practitioner review: ${reviewSummary.reviewLabel} · Independent verification: ${reviewSummary.verifyLabel}`);
  }
  if (knownIssue && knownIssue.corroborated_by_hierarchy) {
    lines.push(`Known compatibility issue (${knownIssue.id}): ${knownIssue.summary}`);
  }
  for (const m of metaBits) {
    if (m && m !== activityStartedText) lines.push(`- ${m}`);
  }
  if (errorSummary) lines.push(`Failure reason: ${errorSummary}`);
  const t = timing || {};
  lines.push(`Execution started: ${formatPractitionerTimestamp(t.started_at, "UTC")}`);
  lines.push(`Runner return / ended: ${formatPractitionerTimestamp(t.ended_at, "UTC")}`);
  if (t.screenshot_captured_at) {
    const sProv = t.screenshot_timestamp_provenance_label || formatTimestampSource(t.screenshot_timestamp_provenance);
    lines.push(`Screenshot captured: ${formatPractitionerTimestamp(t.screenshot_captured_at, "UTC")} (${sProv})`);
  } else {
    lines.push("Screenshot captured: Not recorded");
  }
  if (t.native_puma_started_at || t.native_puma_ended_at) {
    lines.push(`Native PUMA timestamp: ${formatPractitionerTimestamp(t.native_puma_started_at || t.native_puma_ended_at, "UTC")} (Native PUMA recorded timestamp)`);
  }
  const otherArtTs = (Array.isArray(t.artifact_timestamps) ? t.artifact_timestamps : [])
    .filter((a) => a && a.kind !== "Screenshot" && a.captured_at);
  for (const art of otherArtTs.slice(0, 4)) {
    lines.push(`Artefact (${art.name}): ${formatPractitionerTimestamp(art.captured_at, "UTC")} (${art.provenance_label || formatTimestampSource(art.provenance)})`);
  }
  const totalMs = t.total_elapsed_ms ?? legacyDiag?.duration_ms ?? null;
  const timingParts = [
    totalMs != null ? `Duration ${formatTimingOrNotRecorded(totalMs)}` : "",
    t.runner_duration_ms != null ? `Runner ${formatTimingOrNotRecorded(t.runner_duration_ms)}` : "",
  ].filter(Boolean);
  if (timingParts.length) lines.push(`Timing: ${timingParts.join(" · ")}`);
  lines.push(`Timestamp provenance: ${t.timestamp_source_label || formatTimestampSource(t.timestamp_source)} — host dispatch and runner return timestamps do not prove the exact moment an on-device activity occurred.`);
  if (t.run_id || t.attempt_id) {
    lines.push(`Correlation ref: ${[t.run_id ? `Run ${t.run_id}` : "", t.attempt_id ? `Attempt ${t.attempt_id}` : ""].filter(Boolean).join(" · ")}`);
  }
  if (guidance?.summary) lines.push(`Recovery: ${guidance.summary}`);
  if (Array.isArray(guidance?.steps) && guidance.steps.length) {
    for (const s of guidance.steps) lines.push(`  * ${s}`);
  }
  return lines.join("\n");
}

function copyDiagnosticSummary(text, triggerBtn = null) {
  const payload = String(text || "");
  if (navigator.clipboard?.writeText) {
    navigator.clipboard.writeText(payload).then(() => {
      toast("Concise diagnostic summary copied.");
      if (triggerBtn) {
        const prev = triggerBtn.textContent;
        triggerBtn.textContent = "Copied";
        setTimeout(() => { triggerBtn.textContent = prev; }, 1400);
      }
    }).catch(() => toast("Clipboard copy unavailable in this browser context.", true));
  } else {
    toast("Clipboard API unavailable in this browser context.", true);
  }
}

function renderConfigSnapshotHtml(snap) {
  if (!snap || typeof snap !== "object") return "";
  const personaName = snap.assigned_persona?.name || "";
  const acct = snap.configured_account || {};
  const acctDesc = acct.display && acct.identifier && acct.display !== acct.identifier
    ? `${acct.display} (${acct.identifier})`
    : (acct.display || acct.identifier || "None");
  const acctStatusLabels = {
    not_configured: "Not configured",
    persona_fallback: "Persona fallback",
    configured: "Configured (login unconfirmed)",
  };
  const acctStatus = acct.is_login_confirmed
    ? "Login confirmed"
    : (acctStatusLabels[acct.status] || acct.status || "Not configured");
  const revTxt = snap.device_profile_revision ? `Profile rev ${snap.device_profile_revision}` : "";
  const intRev = snap.integration_revision ? String(snap.integration_revision).slice(0, 12) : "—";
  return `<div class="ic-exec-snapshot-box">` +
    `<h4>Configuration at execution</h4>` +
    `<div class="ic-exec-prov-list">` +
      `<div class="ic-exec-prov-row"><span class="ic-exec-prov-lbl">Device</span><span class="ic-exec-prov-val">${esc(snap.device_alias || snap.device_id || "—")}${revTxt ? ` · ${esc(revTxt)}` : ""}</span></div>` +
      (personaName ? `<div class="ic-exec-prov-row"><span class="ic-exec-prov-lbl">Assigned persona</span><span class="ic-exec-prov-val">${esc(personaName)}</span></div>` : "") +
      `<div class="ic-exec-prov-row"><span class="ic-exec-prov-lbl">Configured account</span><span class="ic-exec-prov-val">${esc(acctDesc)} (${esc(acctStatus)})</span></div>` +
      `<div class="ic-exec-prov-row"><span class="ic-exec-prov-lbl">Installed app version</span><span class="ic-exec-prov-val"><code>${esc(snap.app_version_installed || "—")}</code> · rev <code>${esc(intRev)}</code></span></div>` +
    `</div>` +
  `</div>`;
}

function deriveReviewProvenanceModel(rev) {
  const pr = rev?.practitioner_review;
  const prOutcome = pr?.verification_outcome || "";
  const prLabel = prOutcome === "confirmed" ? "✓ Confirmed"
    : prOutcome === "contradicted" ? "✗ Contradicted"
    : prOutcome === "inconclusive" ? "? Unable to confirm"
    : "● Review pending";
  const prCls = prOutcome === "confirmed" ? "ic-prov-ok"
    : prOutcome === "contradicted" ? "ic-prov-bad"
    : prOutcome === "inconclusive" ? "ic-prov-warn"
    : "ic-prov-muted";
  const prStamp = pr?.recorded_at ? ` · ${new Date(pr.recorded_at).toLocaleString()}` : "";
  const prActorNote = pr ? ` (${pr.actor || "practitioner"}${prStamp})` : "";
  const expObsTxt = rev?.expected_state_observed === true ? "✓ Expected state observed"
    : rev?.expected_state_observed === false ? "✗ Expected state not observed"
    : "? Expected state unconfirmed";
  const expObsCls = rev?.expected_state_observed === true ? "ic-prov-ok"
    : rev?.expected_state_observed === false ? "ic-prov-bad"
    : "ic-prov-warn";
  const chips = [
    { cls: rev?.execution_returned ? "ic-prov-ok" : "ic-prov-bad", text: rev?.execution_returned ? "✓ Returned cleanly" : "✗ Did not return cleanly" },
    { cls: expObsCls, text: expObsTxt },
    { cls: rev?.evidence_captured ? "ic-prov-ok" : "ic-prov-muted", text: rev?.evidence_captured ? "✓ Evidence captured" : "— No evidence captured" },
    { cls: prCls, text: prLabel + prActorNote },
    { cls: rev?.independently_verified ? "ic-prov-ok" : "ic-prov-muted", text: rev?.independently_verified ? "✓ Independently verified" : "○ Not independently verified" },
  ];
  return {
    prOutcome,
    actorVal: pr?.actor || getStoredReviewer() || "",
    noteVal: pr?.observed_note || "",
    chipsHtml: `<div class="ic-exec-prov-chips">${chips.map((c) => `<span class="ic-exec-prov-chip ${c.cls}">${esc(c.text)}</span>`).join("")}</div>`,
  };
}

function renderStepReviewFormHtml(rev, idPrefix, radioName = `${idPrefix}-verdict`) {
  if (!rev?.available) return "";
  const { prOutcome, actorVal, noteVal, chipsHtml } = deriveReviewProvenanceModel(rev);
  return `
    <form id="${esc(idPrefix)}-review-form" class="ic-exec-review-box">
      ${chipsHtml}
      <div class="ic-exec-radios" role="radiogroup" aria-label="Practitioner verdict">
        <label class="ic-exec-radio"><input type="radio" name="${esc(radioName)}" value="confirmed"${prOutcome === "confirmed" ? " checked" : ""}><span>I observed the intended activity</span></label>
        <label class="ic-exec-radio"><input type="radio" name="${esc(radioName)}" value="contradicted"${prOutcome === "contradicted" ? " checked" : ""}><span>The intended activity did not occur</span></label>
        <label class="ic-exec-radio"><input type="radio" name="${esc(radioName)}" value="inconclusive"${prOutcome === "inconclusive" ? " checked" : ""}><span>Unable to confirm</span></label>
      </div>
      <div class="ic-exec-review-action-row">
        <input id="${esc(idPrefix)}-actor" type="text" maxlength="80" value="${esc(actorVal)}" placeholder="practitioner" aria-label="Reviewer">
        <input id="${esc(idPrefix)}-note" type="text" maxlength="400" value="${esc(noteVal)}" placeholder="Optional evidence note" aria-label="Evidence note">
        <button type="submit" id="${esc(idPrefix)}-save-btn" class="ic-pill ic-pill-run">Save confirmation</button>
      </div>
    </form>`;
}

async function submitStepReview({ rev, formEl, radioName, actorId, noteId, saveBtnId, runId, selectedNodeId = "" }) {
  const verdictEl = formEl.querySelector(`input[name="${radioName}"]:checked`);
  if (!verdictEl) {
    toast("Select a practitioner confirmation verdict first.", true);
    return;
  }
  const actor = ($(`#${actorId}`, formEl)?.value || "").trim() || "practitioner";
  const observed_note = ($(`#${noteId}`, formEl)?.value || "").trim();
  const saveBtn = $(`#${saveBtnId}`, formEl);
  if (saveBtn) saveBtn.disabled = true;
  try {
    setStoredReviewer(actor);
    await api(`runs/${encodeURIComponent(rev.run_id)}/verify-step`, {
      attempt_id: rev.attempt_id,
      step_id: rev.step_id,
      subject_sha256: rev.subject_sha256,
      operator_verdict: verdictEl.value,
      actor,
      observed_note,
    });
    const refreshed = runId ? await api(`scenario-runs/${encodeURIComponent(runId)}`) : null;
    if (refreshed && state.activeRunId && state.activeRunId === runId) {
      state.activeRun = refreshed;
    }
    renderCanvas();
    if (!$("#exec-node-popover")?.hidden && state.execPopoverNodeId) {
      openExecNodePopover(state.execPopoverNodeId);
    }
    if ($("#aux-dialog")?.open && $("#aux-dialog-body")?.dataset.runInspector === runId && refreshed) {
      openExecutionInspector(
        refreshed,
        $("#aux-dialog-body")._runHistory || [],
        selectedNodeId || null,
        $("#aux-dialog-body")._inspOpts || {},
      );
    }
    void refreshRunsSummaryBadge();
    if (state.recording?.id) void refreshRecording();
    void validateCurrentScenario(true);
    playSound("interface", "save");
    toast("Practitioner confirmation saved.");
  } catch (err) {
    toast(err.message, true);
  } finally {
    if (saveBtn) saveBtn.disabled = false;
  }
}

function execToneClassForBadge(badgeKey) {
  if (badgeKey === "running") return "tone-running";
  if (badgeKey === "verified") return "tone-verified";
  if (badgeKey === "confirmed") return "tone-passed";
  if (badgeKey === "returned" || badgeKey === "passed") return "tone-returned";
  if (badgeKey === "needs_review" || badgeKey === "inconclusive") return "tone-review";
  if (badgeKey === "failed" || badgeKey === "rejected") return "tone-failed";
  return "tone-skipped";
}

function openExecNodePopover(execNodeId, anchorEl = null) {
  const srun = state.activeRun;
  const pop = $("#exec-node-popover");
  if (!srun || !pop) return;
  const runNode = srun.nodes?.[execNodeId];
  if (!runNode) return;
  const preserveSame = !pop.hidden && state.execPopoverNodeId === execNodeId;
  const prevTechOpen = preserveSame ? Boolean($(".ic-exec-tech", pop)?.open) : false;
  const prevTraceOpen = preserveSame ? Boolean($(".ic-exec-traceback-details", pop)?.open) : false;
  const prevSnapOpen = preserveSame ? Boolean($(".ic-exec-snap-details", pop)?.open) : false;
  const prevPreviewUrl = preserveSame && !$("#exec-preview-pop", pop)?.hidden ? ($("#exec-preview-pop", pop)?.dataset?.activeUrl || "") : "";
  closePopovers("exec-node-popover");
  state.execPopoverNodeId = execNodeId;

  const meta = srun.node_meta?.[execNodeId] || {};
  const diag = runNode.diagnostic_summary || {};
  const legacyDiag = srun.fitness?.node_diagnostics?.[execNodeId] || {};
  const badge = deriveExecNodeBadge(runNode);
  const toneCls = execToneClassForBadge(badge.key);
  pop.classList.remove("tone-running", "tone-verified", "tone-passed", "tone-returned", "tone-review", "tone-failed", "tone-skipped");
  pop.classList.add(toneCls);

  const appId = diag.app_id || meta.app_id || state.scenario.nodes.find((n) => n.id === execNodeId)?.app_id || "";
  const appName = diag.app_name || meta.app_name || state.apps[appId]?.name || appId || "Action";
  const actionLabel = diag.action_label || meta.label || state.scenario.nodes.find((n) => n.id === execNodeId)?.label || execNodeId;
  const bpLine = meta.blueprint_label
    ? `<div class="ic-muted" style="font-size:11px;">Blueprint: ${esc(meta.blueprint_label)}${meta.step_index ? ` · Step ${meta.step_index}/${meta.step_total || "?"}` : ""}</div>`
    : "";

  const headline = diag.headline || legacyDiag.reconciliation_reason || runNode.outcome || runNode.error || `State: ${badge.label}`;
  const reviewSummary = derivePractitionerReviewSummary(runNode);
  const stageLabel = diag.execution_stage_label || diag.execution_stage || "Not recorded";
  const knownIssue = diag.known_compatibility_issue?.corroborated_by_hierarchy ? diag.known_compatibility_issue : null;
  const compatCardHtml = (diag.installed_version || diag.supported_version || diag.execution_stage || knownIssue)
    ? `<div class="ic-exec-compat-card">` +
        `<div class="ic-exec-compat-grid">` +
          `<div class="ic-exec-compat-cell"><span>Installed version</span><strong>${esc(diag.installed_version || "Not recorded")}</strong></div>` +
          `<div class="ic-exec-compat-cell"><span>Supported version</span><strong>${esc(diag.supported_version || "Pinned")}</strong></div>` +
          `<div class="ic-exec-compat-cell"><span>Execution stage</span><strong>${esc(stageLabel)}</strong></div>` +
        `</div>` +
        (knownIssue
          ? `<div class="ic-exec-known-issue" role="note"><strong>${esc(knownIssue.title || "Matches known compatibility issue")} (${esc(knownIssue.id)})</strong><div>${esc(knownIssue.summary)}</div><div class="ic-muted" style="margin-top:2px;color:#78350f;">${esc(knownIssue.detail)}</div></div>`
          : "") +
      `</div>`
    : "";

  const paramsObj = diag.parameters || legacyDiag.parameters || {};
  const paramSummary = Object.entries(paramsObj)
    .filter(([, v]) => v !== "" && v !== null && v !== undefined)
    .slice(0, 5)
    .map(([k, v]) => `${k}: ${typeof v === "object" ? JSON.stringify(v) : String(v)}`)
    .join(" · ");

  const evidenceItems = collectNodeEvidence(runNode, diag, legacyDiag);
  const evidenceHtml = evidenceItems.length
    ? `<div class="ic-pop-ev-strip"><span class="ic-pop-section-mini-lbl">Captured evidence</span>${renderEvidenceBarHtml(evidenceItems, "pop")}</div>`
    : `<div class="ic-pop-ev-strip"><span class="ic-pop-section-mini-lbl">Captured evidence</span><div class="ic-muted" style="font-size:11.5px;">No screenshot, UI hierarchy, or GTL artefact recorded for this step.</div></div>`;

  const guidance = diag.recovery_guidance;
  let guidanceHtml = "";
  if (guidance && (guidance.summary || (guidance.steps || []).length || guidance.retry_allowed_safely === false)) {
    const stepsList = Array.isArray(guidance.steps) && guidance.steps.length
      ? `<ul>${guidance.steps.map((s) => `<li>${esc(s)}</li>`).join("")}</ul>`
      : "";
    const retryMsg = diag.activity_started === false
      ? "Automatic retry disabled: inspect captured screen and resolve navigation/interruption state first."
      : "Automatic retry blocked: re-running is unsafe because the activity may have occurred on device.";
    const retryWarn = guidance.retry_allowed_safely === false
      ? `<div class="ic-exec-guidance-blocked">${retryMsg}</div>`
      : "";
    guidanceHtml = `<details class="ic-details ic-exec-guidance-details">` +
      `<summary>Recovery guidance</summary>` +
      `<div class="ic-exec-guidance" style="margin-top:6px;">` +
        (guidance.summary ? `<strong>Guidance:</strong> ${esc(guidance.summary)}` : "") +
        stepsList + retryWarn +
      `</div>` +
    `</details>`;
  }

  const tech = diag.technical || {};
  const techDetails = [
    deviceById(runNode.device_id)?.alias ? `Device: ${deviceById(runNode.device_id).alias}` : (runNode.device_id ? `Device: ${runNode.device_id}` : ""),
    runNode.run_id ? `Evidence run: ${runNode.run_id}` : "",
    (tech.observed_states || legacyDiag.observed_states)?.length ? `Observed states: ${(tech.observed_states || legacyDiag.observed_states).join(", ")}` : "",
    tech.foreground_package || legacyDiag.foreground_package ? `Foreground package: ${tech.foreground_package || legacyDiag.foreground_package}` : "",
    tech.appium_error || legacyDiag.appium_error ? `Appium error: ${tech.appium_error || legacyDiag.appium_error}` : "",
    runNode.error ? `Error: ${runNode.error}` : "",
  ].filter(Boolean).join("\n");
  const rawTrace = String(tech.traceback || legacyDiag.traceback || "").trim();
  const conciseSummaryText = buildConciseDiagnosticText({
    actionLabel,
    appName,
    statusLabel: badge.label,
    execStatusLabel: badge.label,
    reviewSummary,
    durationText: badge.durationText,
    headline,
    activityStartedText: diag.activity_started_text || "",
    metaBits: [
      stageLabel ? `Stage: ${stageLabel}` : "",
      diag.version_drift ? `Installed version ${diag.installed_version || "?"} vs supported ${diag.supported_version || "?"}` : "",
    ].filter(Boolean),
    knownIssue,
    guidance,
    timing: runNode.timing,
    legacyDiag,
    errorSummary: runNode.error || tech.appium_error || legacyDiag.appium_error || "",
    isSynthetic: Boolean(srun?.is_synthetic_simulation || srun?.execution_channel === "synthetic" || runNode?.is_synthetic_simulation),
  });

  const rev = runNode.review;
  const reviewHtml = renderStepReviewFormHtml(rev, "exec-pop", "exec-verdict");
  const snapHtml = runNode.configuration_snapshot
    ? `<details class="ic-details ic-exec-snap-details" data-exec-section="8-config"${prevSnapOpen ? " open" : ""}><summary>Configuration at execution</summary>${renderConfigSnapshotHtml(runNode.configuration_snapshot)}</details>`
    : "";

  pop.innerHTML = `
    <div class="ic-exec-pop-head">
      <div class="ic-exec-pop-title">
        ${appId ? appLogo(appId, 18) : ""}
        <div>
          <strong>${esc(actionLabel)} · ${esc(appName)}</strong>
          ${bpLine}
        </div>
        <span class="ic-node-status ${badge.pillCls}" style="margin-top:0;">${esc(badge.label)}${badge.durationText ? ` · ${esc(badge.durationText)}` : ""}</span>
      </div>
      <div class="ic-exec-pop-actions">
        <button type="button" id="exec-pop-full-btn" class="ic-btn-xs" title="Open full-run Execution Inspector at this step">Full view</button>
        <button type="button" id="exec-pop-copy-btn" class="ic-btn-xs ic-copy-diag-btn" title="Copy concise diagnostic summary without raw traceback">Copy summary</button>
        <button type="button" id="exec-pop-close" class="ic-mini-btn" aria-label="Close" title="Close (Esc)">✕</button>
      </div>
    </div>
    <div class="ic-exec-pop-body">
      <div class="ic-pop-hero ${toneCls}">
        <p class="ic-exec-headline" data-exec-section="1-outcome"><strong>${esc(headline)}</strong></p>
        ${diag.activity_started_text ? `<div class="ic-exec-activity-started ic-muted" data-exec-section="2-activity">${esc(diag.activity_started_text)}${paramSummary ? ` (${esc(paramSummary)})` : ""}</div>` : ""}
      </div>
      ${compatCardHtml ? `<div data-exec-section="3-compat">${compatCardHtml}</div>` : ""}
      <div data-exec-section="4-evidence">${evidenceHtml}</div>
      <div class="ic-exec-timing-block" data-exec-section="5-timing"><h4>Execution timing</h4>${renderTimingGridHtml(runNode.timing, legacyDiag)}<div class="ic-muted" style="font-size:10.5px;">Host start and runner return timestamps reflect the workstation clock and do not prove the exact moment an on-device activity occurred.</div></div>
      ${guidanceHtml ? `<div data-exec-section="6-recovery">${guidanceHtml}</div>` : ""}
      <details class="ic-details ic-exec-tech" data-exec-section="7-technical"${prevTechOpen ? " open" : ""}>
        <summary>Technical diagnostics</summary>
        ${techDetails ? `<pre class="ic-log-pre" style="max-height:140px;">${esc(techDetails)}</pre>` : `<div class="ic-muted">No additional technical metadata recorded.</div>`}
        ${rawTrace ? `<details class="ic-details ic-exec-traceback-details"${prevTraceOpen ? " open" : ""}><summary>Raw technical traceback</summary><pre class="ic-log-pre" style="max-height:170px;">${esc(rawTrace)}</pre></details>` : ""}
      </details>
      ${reviewHtml}
      ${snapHtml}
    </div>
  `;

  pop.hidden = false;
  $("#exec-pop-full-btn", pop)?.addEventListener("click", () => {
    closeExecNodePopover();
    openExecutionInspector(srun, [], execNodeId);
  });
  const copyBtn = $("#exec-pop-copy-btn", pop);
  if (copyBtn) {
    copyBtn.dataset.diagSummary = conciseSummaryText;
    copyBtn.addEventListener("click", () => copyDiagnosticSummary(conciseSummaryText, copyBtn));
  }
  positionExecNodePopover(anchorEl, execNodeId);
  if (prevPreviewUrl) {
    const matchEv = evidenceItems.find((ev) => ev.url === prevPreviewUrl);
    if (matchEv) {
      void showEvidencePreview($("#exec-preview-pop", pop), matchEv).then(() => positionExecNodePopover(anchorEl, execNodeId));
    }
  }

  $("#exec-pop-close", pop)?.addEventListener("click", closeExecNodePopover);
  for (const prevBtn of $$("[data-exec-preview]", pop)) {
    prevBtn.addEventListener("click", () => {
      const ev = evidenceItems[Number(prevBtn.dataset.evIdx)];
      void showEvidencePreview($("#exec-preview-pop", pop), ev).then(() => positionExecNodePopover(anchorEl, execNodeId));
    });
  }
  const revForm = $("#exec-pop-review-form", pop);
  if (revForm && rev?.available) {
    revForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      await submitStepReview({
        rev,
        formEl: revForm,
        radioName: "exec-verdict",
        actorId: "exec-pop-actor",
        noteId: "exec-pop-note",
        saveBtnId: "exec-pop-save-btn",
        runId: srun.id || state.activeRunId,
      });
    });
  }
}

function renderBlueprintCanvasNode(n, commonMeta) {
  const { selCls, snapCls, incompleteCls, stInfo, density = "detailed", showExecOnCanvas = true } = commonMeta;
  const densityCls = density === "technical" ? " ic-node-technical" : (density === "compact" ? " ic-node-compact" : " ic-node-detailed");
  const bp = n.blueprint || {};
  const snap = bp.pinned_snapshot || {};
  const steps = snap.steps || [];
  const roles = snap.roles || [];
  const roleBindings = bp.role_bindings || {};
  const expanded = Boolean(bp.expanded);
  const ver = bp.version || snap.version || "1.0";
  const reps = Math.max(1, Number(bp.repetitions || 1));
  const stepCount = steps.length * reps;
  const updateInfo = state.lastValidation?.blueprint_updates?.[n.id];

  // Aggregate execution or test states from expanded node IDs (n.id__...)
  const prefix = `${n.id}__`;
  const effectiveTest = state.activeTest || (!state.lastValidation?.latest_test?.stale ? state.lastValidation?.latest_test : null);
  const runEntries = showExecOnCanvas
    ? Object.entries(state.activeRun?.nodes || {}).filter(([k]) =>
        k === n.id || k.startsWith(prefix) || state.activeRun?.node_meta?.[k]?.blueprint_node_id === n.id
      )
    : [];
  const testEntries = (effectiveTest?.step_results || []).filter((r) => r.node_id === n.id || String(r.node_id || "").startsWith(prefix));
  const stepStatesList = state.lastValidation?.blueprint_step_states?.[n.id] || stInfo?.steps || [];

  const issues = state.nodeIssues?.[n.id] || [];
  const opStatus = stInfo?.operational_status || "ready";
  const opIssues = stInfo?.operational_issues || [];
  const matchesStepSuffix = (rawId, sid) => String(rawId || "") === `${n.id}__${sid}` || String(rawId || "").endsWith(`__${sid}`);
  const runActive = ["running", "cancelling"].includes(state.activeRun?.state);
  const runDone = runEntries.some(([, v]) => v.state && v.state !== "pending");
  let statusHtml = "";
  let bpExecAccentCls = "";
  if (runDone || (runEntries.length > 0 && (runActive || ["failed", "cancelled", "completed", "completed_with_review"].includes(state.activeRun?.state)))) {
    const derived = runEntries.map(([k, v]) => [k, v, deriveExecNodeBadge(v)]);
    const total = derived.length;
    const verifiedCnt = derived.filter(([, , b]) => b.key === "verified").length;
    const confirmedCnt = derived.filter(([, , b]) => b.key === "confirmed").length;
    const rejectedCnt = derived.filter(([, , b]) => b.key === "rejected").length;
    const failedCnt = derived.filter(([, , b]) => b.key === "failed").length;
    const reviewCnt = derived.filter(([, , b]) => b.key === "needs_review").length;
    const runningCnt = derived.filter(([, , b]) => b.key === "running").length;
    const passedCnt = derived.filter(([, v]) => v.state === "passed").length;
    const cancelledCnt = derived.filter(([, , b]) => b.key === "cancelled").length;
    const skippedCnt = derived.filter(([, , b]) => b.key === "skipped").length;
    const execDoneCnt = derived.filter(([, v]) => ["passed", "failed", "inconclusive"].includes(v.state)).length;
    const awaitingReviewCnt = derived.filter(([, v, b]) =>
      b.key === "needs_review" || (v.state !== "failed" && v.review?.available && !v.review?.practitioner_review && !v.review?.independently_verified)
    ).length;

    // Order blueprint segments cleanly by srun.ordered_node_ids so progress track matches execution order
    const orderIdx = new Map((state.activeRun?.ordered_node_ids || []).map((id, i) => [id, i]));
    const orderedDerived = [...derived].sort(([a], [b]) => {
      const ia = orderIdx.has(a) ? orderIdx.get(a) : 999999;
      const ib = orderIdx.has(b) ? orderIdx.get(b) : 999999;
      return ia - ib;
    });

    // Aggregate authoritative elapsed timer across child records (no invented breakdowns)
    const startTimes = orderedDerived.map(([, v]) => Date.parse(v.started_at || "")).filter(Number.isFinite);
    const endTimes = orderedDerived.map(([, v]) => Date.parse(v.ended_at || "")).filter(Number.isFinite);
    const firstStartIso = startTimes.length
      ? orderedDerived
          .filter(([, v]) => Number.isFinite(Date.parse(v.started_at || "")))
          .sort(([, a], [, b]) => Date.parse(a.started_at) - Date.parse(b.started_at))[0]?.[1]?.started_at || ""
      : "";
    let bpDurHtml = "";
    if (runningCnt > 0 && firstStartIso) {
      const liveElapsed = formatExecDuration(Math.max(0, Date.now() - Date.parse(firstStartIso)));
      bpDurHtml = `<span class="ic-node-exec-dur" data-live-started-at="${esc(firstStartIso)}">${esc(liveElapsed)}</span>`;
    } else if (startTimes.length && endTimes.length) {
      const aggMs = Math.max(0, Math.max(...endTimes) - Math.min(...startTimes));
      bpDurHtml = `<span class="ic-node-exec-dur">${esc(formatExecDuration(aggMs))}</span>`;
    }

    // Active blueprint iteration tracking (fixes rAll[rAll.length-1] showing queued iteration)
    const runningChild = orderedDerived.find(([, , b]) => b.key === "running");
    const nonPendingChildren = orderedDerived.filter(([, v]) => v.state && v.state !== "pending");
    const activeRep = runningChild
      ? bpEntryRepIndex(n.id, runningChild[0], state.activeRun)
      : (nonPendingChildren.length ? Math.max(...nonPendingChildren.map(([k]) => bpEntryRepIndex(n.id, k, state.activeRun))) : 1);

    let lbl = "";
    let pillCls = "ic-st-pending";
    let headBadgeKey = "pending";
    if (runningCnt > 0) {
      lbl = `Running (${execDoneCnt}/${total})`;
      pillCls = "ic-st-running";
      bpExecAccentCls = " ic-exec-running";
      headBadgeKey = "running";
    } else if (failedCnt > 0 || rejectedCnt > 0) {
      lbl = rejectedCnt > 0 && failedCnt === 0 ? `Rejected (${rejectedCnt}/${total})` : `Failed (${failedCnt + rejectedCnt}/${total})`;
      pillCls = "ic-st-failed";
      bpExecAccentCls = " ic-exec-red";
      headBadgeKey = "failed";
    } else if (reviewCnt > 0) {
      lbl = `Needs review (${reviewCnt}/${total})`;
      pillCls = "ic-st-needs-review";
      bpExecAccentCls = " ic-exec-amber";
      headBadgeKey = "needs_review";
    } else if (verifiedCnt > 0 && verifiedCnt === total) {
      lbl = `Verified (${verifiedCnt}/${total})`;
      pillCls = "ic-st-verified";
      bpExecAccentCls = " ic-exec-verified";
      headBadgeKey = "verified";
    } else if ((confirmedCnt + verifiedCnt) > 0 && (confirmedCnt + verifiedCnt) === total) {
      const resolvedCnt = confirmedCnt + verifiedCnt;
      lbl = verifiedCnt > 0 ? `Confirmed (${resolvedCnt}/${total}) · ${verifiedCnt} verified` : `Confirmed (${resolvedCnt}/${total})`;
      pillCls = "ic-st-confirmed";
      bpExecAccentCls = " ic-exec-green";
      headBadgeKey = "confirmed";
    } else if (passedCnt === total) {
      const extras = [];
      if (verifiedCnt > 0) extras.push(`${verifiedCnt} verified`);
      if (confirmedCnt > 0) extras.push(`${confirmedCnt} confirmed`);
      lbl = extras.length ? `Returned (${passedCnt}/${total}) · ${extras.join(" · ")}` : `Returned (${passedCnt}/${total})`;
      pillCls = "ic-st-returned";
      bpExecAccentCls = " ic-exec-returned";
      headBadgeKey = "returned";
    } else if (cancelledCnt > 0) {
      lbl = `Cancelled (${execDoneCnt}/${total})`;
      pillCls = "ic-st-cancelled";
      bpExecAccentCls = " ic-exec-muted";
      headBadgeKey = "cancelled";
    } else if (skippedCnt > 0) {
      lbl = `skipped (${execDoneCnt}/${total})`;
      pillCls = "ic-st-skipped";
      bpExecAccentCls = " ic-exec-muted";
      headBadgeKey = "skipped";
    } else if (runActive) {
      lbl = execDoneCnt > 0 ? `Running (${execDoneCnt}/${total})` : `Queued (0/${total})`;
      pillCls = execDoneCnt > 0 ? "ic-st-running" : "ic-st-pending";
      bpExecAccentCls = execDoneCnt > 0 ? " ic-exec-running" : " ic-exec-muted";
      headBadgeKey = execDoneCnt > 0 ? "running" : "pending";
    } else {
      lbl = `skipped (${execDoneCnt}/${total})`;
      pillCls = "ic-st-skipped";
      bpExecAccentCls = " ic-exec-muted";
      headBadgeKey = "skipped";
    }

    const inspectCandidate = (
      orderedDerived.find(([, , b]) => b.key === "failed" || b.key === "rejected") ||
      orderedDerived.find(([, , b]) => b.key === "needs_review") ||
      orderedDerived.find(([, v]) => v.review?.available && !v.review?.practitioner_review) ||
      orderedDerived.find(([, v]) => v.review?.available) ||
      orderedDerived[0]
    )?.[0] || n.id;

    const firstUnreviewedChildId = orderedDerived.find(([, v, b]) =>
      b.key === "needs_review" || (v.review?.available && !v.review?.practitioner_review && !v.review?.independently_verified)
    )?.[0] || inspectCandidate;

    const bpTrackHtml = orderedDerived.length
      ? `<div class="ic-bp-progress-wrap"><div class="ic-bp-progress-track">${orderedDerived.map(([cid, , b], sIdx) => {
          const cMeta = state.activeRun?.node_meta?.[cid];
          const cTitle = `${cMeta?.label || cid}: ${b.label}${b.durationText ? ` (${b.durationText})` : ""}`;
          return `<button type="button" class="ic-bp-prog-seg ic-bp-prog-seg-${esc(b.key)}" data-inspect-exec-node="${esc(cid)}" title="${esc(cTitle)}" aria-label="Step ${sIdx + 1}: ${esc(cTitle)}"></button>`;
        }).join("")}</div></div>`
      : "";

    const bpIterBadge = reps > 1
      ? `<span class="ic-bp-iter-pill" title="Active blueprint repetition ${activeRep} of ${reps}">Iter ${activeRep}/${reps}</span>`
      : "";
    const bpReviewBadge = awaitingReviewCnt > 0
      ? `<button type="button" class="ic-bp-review-chip" data-inspect-exec-node="${esc(firstUnreviewedChildId)}" title="Click to review awaiting child action">${awaitingReviewCnt} review</button>`
      : "";

    statusHtml = bpTrackHtml +
      `<div class="ic-node-exec-row">` +
      `<button type="button" class="ic-node-status ic-node-exec-btn ${pillCls}" data-inspect-exec-node="${esc(inspectCandidate)}" title="Click to inspect execution diagnostics &amp; confirmation">${execBadgeIconSvg(headBadgeKey)}${esc(lbl)}</button>` +
      `<span class="ic-node-exec-right">${bpIterBadge}${bpReviewBadge}${bpDurHtml}</span>` +
      `</div>`;
  } else if (testEntries.length) {
    const firstFailEntry = testEntries.find((r) => r.status === "failed");
    const hasInconc = testEntries.some((r) => r.status === "inconclusive");
    const firstFailStepIdx = firstFailEntry ? steps.findIndex((st) => matchesStepSuffix(firstFailEntry.node_id, st.id)) : -1;
    const cls = firstFailEntry ? "ic-st-failed" : (hasInconc ? "ic-st-stale" : (testEntries.length >= stepCount ? "ic-st-tested" : "ic-st-configured"));
    const lbl = firstFailEntry
      ? `step ${firstFailStepIdx >= 0 ? firstFailStepIdx + 1 : testEntries.length}/${stepCount} failed`
      : hasInconc
        ? `needs review (${testEntries.length}/${stepCount})`
        : (testEntries.length >= stepCount ? `test: ${testEntries.length}/${stepCount}` : `step ${testEntries.length}/${stepCount}`);
    const tip = firstFailEntry
      ? `${firstFailEntry.label}: ${firstFailEntry.observation || "failed"}`
      : testEntries.map((r) => `${r.label}: ${r.status}`).join("; ");
    statusHtml = `<div class="ic-node-status ${cls}" title="${esc(tip)}">${esc(lbl)}</div>`;
  } else if (issues.length) {
    const fix = state.nodeFixes?.[n.id];
    const baseLbl = fix?.label || "Configure blueprint";
    const lbl = issues.length > 1 ? `${issues.length} issues · ${baseLbl}` : baseLbl;
    statusHtml = `<button type="button" class="ic-node-status ic-node-fix-btn ic-st-failed" data-fix-node="${esc(n.id)}" title="${esc(issues.join("; "))} — Click to resolve">${esc(lbl)}</button>`;
  } else if (state.lastValidation?.logical_valid) {
    const mappedDevs = Object.values(roleBindings).map((did) => deviceById(did)).filter(Boolean);
    const allOnline = mappedDevs.length > 0 && mappedDevs.every((d) => d.state === "device");
    const verSt = state.lastValidation?.verification_status;
    if (verSt === "stale_test") statusHtml = `<div class="ic-node-status ic-st-stale" title="Material change since last run">Stale</div>`;
    else if (verSt === "rejected" || verSt === "contradicted") statusHtml = `<div class="ic-node-status ic-st-failed" title="Practitioner review rejected an observed outcome">Review rejected</div>`;
    else if (verSt === "failed") statusHtml = `<div class="ic-node-status ic-st-failed" title="Last run reported a failure — inspect step results or logs">Run failed</div>`;
    else if (verSt === "needs_review") statusHtml = `<div class="ic-node-status ic-st-stale" title="Last run requires manual review or had uncertain verification — not an unconditional pass">Needs review</div>`;
    else if (verSt === "verified_passed") statusHtml = `<div class="ic-node-status ic-st-verified" title="Physical execution independently verified">Verified</div>`;
    else if (verSt === "confirmed_passed") statusHtml = `<div class="ic-node-status ic-st-confirmed" title="Practitioner confirmed">Confirmed</div>`;
    else if (verSt === "returned_unconfirmed") statusHtml = `<div class="ic-node-status ic-st-returned" title="Runner returned; practitioner confirmation pending">Last run: returned</div>`;
    else if (opStatus === "offline" || !allOnline) statusHtml = `<div class="ic-node-status ic-st-offline" title="${esc(opIssues.join("; ") || "Assigned phone is offline")}">Device offline</div>`;
    else if (opStatus === "missing_app") statusHtml = `<div class="ic-node-status ic-st-state" title="${esc(opIssues.join("; "))}">Missing app</div>`;
    else if (opStatus === "version_drift") statusHtml = `<div class="ic-node-status ic-st-stale" title="${esc(opIssues.join("; "))}">Version drift</div>`;
    else if (state.lastValidation?.operational_ready && stInfo?.state_status !== "unknown" && opStatus === "ready") statusHtml = `<div class="ic-node-status ic-st-validated">Ready to run</div>`;
    else statusHtml = `<div class="ic-node-status ic-st-configured" title="${esc(opIssues.join("; ") || "Configured cleanly; operational checks pending")}">Configured</div>`;
  }

  const rolePills = roles.map((r) => {
    const did = roleBindings[r.id] || "";
    const dev = deviceById(did);
    const col = dev ? dev.color : "#cbd5e1";
    const lbl = dev ? dev.alias : `Map ${r.label}`;
    return `<span class="ic-bp-pill" title="${esc(r.label)}"><span class="ic-dot" style="background-color:${esc(col)}"></span> ${esc(roles.length > 1 ? `${r.label}: ${lbl}` : lbl)}</span>`;
  });
  const paramValues = bp.param_values || {};
  const paramPills = (snap.exposed_params || []).slice(0, density === "technical" ? 4 : 2).map((p) => {
    const val = String(paramValues[p.name] ?? p.default ?? "").trim();
    if (!val) return "";
    const mv = formatMagicVarInfo(val);
    const shortVal = mv ? mv.text : (val.startsWith("{{") ? val.replace(/^\{\{|\}\}$/g, "") : val);
    const varCls = mv ? " ic-bp-pill-var" : "";
    const prefix = mv ? `<span aria-hidden="true">✦</span> ` : "";
    return `<span class="ic-bp-pill ic-bp-pill-param${varCls}" title="${esc(`${p.label || p.name}: ${val}`)}">${prefix}${esc(shortVal)}</span>`;
  }).filter(Boolean);
  const updatePill = updateInfo?.has_update
    ? `<button type="button" class="ic-bp-pill ic-bp-pill-warn" data-bp-upgrade="${esc(n.id)}" title="${esc(`Library has v${updateInfo.latest_version} — click to inspect diff`)}">Update v${esc(updateInfo.latest_version)}</button>`
    : "";

  let stepsHtml = "";
  if (expanded) {
    const runningForExp = runEntries.find(([, v]) => v.state === "running");
    const nonPendingForExp = runEntries.filter(([, v]) => v.state && v.state !== "pending");
    const detectedActiveRep = runningForExp
      ? bpEntryRepIndex(n.id, runningForExp[0], state.activeRun)
      : (nonPendingForExp.length ? Math.max(...nonPendingForExp.map(([k]) => bpEntryRepIndex(n.id, k, state.activeRun))) : 1);
    const viewRep = reps > 1
      ? Math.min(reps, Math.max(1, Number(state.bpActiveRep?.[n.id] || detectedActiveRep || 1)))
      : 1;
    const scopedRunEntries = (reps > 1 && runEntries.length)
      ? runEntries.filter(([k]) => bpEntryRepIndex(n.id, k, state.activeRun) === viewRep)
      : runEntries;
    const effectiveRunEntries = scopedRunEntries.length ? scopedRunEntries : runEntries;

    let iterStripHtml = "";
    if (reps > 1 && runEntries.length) {
      const iterBtns = [];
      for (let rIdx = 1; rIdx <= reps; rIdx += 1) {
        const repRows = runEntries.filter(([k]) => bpEntryRepIndex(n.id, k, state.activeRun) === rIdx);
        const repRunning = repRows.some(([, v]) => v.state === "running");
        const repFailed = repRows.some(([, v]) => v.state === "failed" || deriveExecNodeBadge(v).key === "rejected");
        const repDone = repRows.length > 0 && repRows.every(([, v]) => ["passed", "failed", "inconclusive", "skipped", "cancelled", "not_attempted"].includes(v.state));
        const mark = repRunning ? " ●" : (repFailed ? " ✕" : (repDone ? " ✓" : ""));
        iterBtns.push(
          `<button type="button" class="ic-bp-iter-btn${repRunning ? " ic-bp-iter-run" : ""}" data-bp-rep-pick="${esc(n.id)}" data-bp-rep="${rIdx}" aria-pressed="${viewRep === rIdx ? "true" : "false"}" title="View blueprint iteration ${rIdx} of ${reps}">Iter ${rIdx}${mark}</button>`
        );
      }
      iterStripHtml = `<div class="ic-bp-iter-strip">${iterBtns.join("")}</div>`;
    }

    const firstFailedStepIdx = steps.findIndex((st) => {
      const rAll = effectiveRunEntries.filter(([k]) => matchesStepSuffix(k, st.id));
      const tAll = testEntries.filter((r) => matchesStepSuffix(r.node_id, st.id));
      return rAll.some(([, v]) => v.state === "failed") || tAll.some((r) => r.status === "failed");
    });
    const testHalted = effectiveTest?.status === "failed";
    const runHalted = ["failed", "cancelled"].includes(state.activeRun?.state || "");
    let prevStepRowCls = "";
    const stepRows = steps.map((st, idx) => {
      const rDid = roleBindings[st.role_id] || "";
      const rDev = deviceById(rDid);
      const rRole = roles.find((r) => r.id === st.role_id);
      const expMatches = stepStatesList.filter((s) => s.internal_step_id === st.id);
      const stepIssues = expMatches.flatMap((s) => s.issues || []);
      const hasErr = stepIssues.length > 0;
      const stepOpIssues = expMatches.flatMap((s) => s.operational_issues || []);
      const stepOpBad = expMatches.some((s) => s.operational_status && s.operational_status !== "ready");
      const rAll = effectiveRunEntries.filter(([k]) => matchesStepSuffix(k, st.id));
      const runMatch = rAll.find(([, v]) => v.state === "running") || rAll.find(([, v]) => v.state === "failed") || rAll.find(([, v]) => v.state === "inconclusive") || rAll[rAll.length - 1];
      const tAll = testEntries.filter((r) => matchesStepSuffix(r.node_id, st.id));
      const testMatch = tAll.find((r) => r.status === "failed") || tAll.find((r) => r.status === "inconclusive") || tAll[tAll.length - 1];
      const haltedLater = firstFailedStepIdx >= 0 && idx > firstFailedStepIdx && !testMatch && (!runMatch || runMatch[1].state === "pending" || runMatch[1].state === "skipped") && (testHalted || runHalted);
      const shortBadge = expMatches.find((s) => s.short_badge)?.short_badge || "";

      const runBadge = runMatch ? deriveExecNodeBadge(runMatch[1]) : null;
      const runNodeId = runMatch ? runMatch[0] : "";
      const childMeta = runNodeId ? state.activeRun?.node_meta?.[runNodeId] : null;
      const stepLabel = st.label || childMeta?.label || st.action_id;

      const stBadge = runBadge && runMatch[1].state !== "pending"
        ? runBadge.label
        : (testMatch ? `test:${testMatch.status === "inconclusive" ? "review" : testMatch.status}` : (haltedLater ? "Skipped (halted)" : (hasErr ? (shortBadge || "Issue") : (stepOpBad ? shortBadge : ""))));
      const rowCls = hasErr || runBadge?.key === "failed" || runBadge?.key === "rejected" || testMatch?.status === "failed"
        ? " ic-bp-step-err"
        : (runBadge?.key === "running"
          ? " ic-bp-step-run"
          : (testMatch?.status === "inconclusive" || runBadge?.key === "needs_review" || stepOpBad
            ? " ic-bp-step-warn"
            : (haltedLater || runBadge?.key === "skipped" || runBadge?.key === "cancelled"
              ? " ic-bp-step-skip"
              : (runBadge?.key === "passed" || runBadge?.key === "confirmed" || runBadge?.key === "verified" || testMatch?.status === "passed" ? " ic-bp-step-pass" : ""))));
      const stepFix = expMatches.find((s) => s.fix)?.fix;
      const execInspectAttr = runMatch ? ` data-inspect-exec-node="${esc(runNodeId)}"` : "";
      const fixIdxAttr = !execInspectAttr && stepFix && (hasErr || stepOpBad)
        ? ` data-fix-bp-step="${esc(JSON.stringify(stepFix))}"`
        : "";
      const tipParts = [
        ...stepIssues,
        ...stepOpIssues,
        testMatch?.observation || runMatch?.[1]?.diagnostic_summary?.headline || runMatch?.[1]?.error || runMatch?.[1]?.outcome || "",
        haltedLater ? `Not executed because step ${firstFailedStepIdx + 1} failed.` : "",
      ].filter(Boolean);
      const rightTxt = stBadge || rDev?.alias || rRole?.label || st.app_id;
      const durHtml = runBadge?.durationText
        ? `<span class="ic-node-exec-dur"${runBadge.liveStartedAt ? ` data-live-started-at="${esc(runBadge.liveStartedAt)}"` : ""}>${esc(runBadge.durationText)}</span>`
        : "";
      const rightHtml = stBadge
        ? `<span class="ic-bp-step-right">${durHtml}<span class="ic-bp-step-badge">${esc(rightTxt)}</span></span>`
        : (density === "compact" ? "" : `<span class="ic-muted">${esc(rightTxt)}</span>`);
      const stepIcon = st.app_id ? appLogo(st.app_id, 14) : "";
      const stepTechSub = density === "technical"
        ? `<div class="ic-bp-step-tech"><code>${esc(st.app_id || "")}.${esc(st.action_id || "")}</code>${runMatch?.[1]?.run_id ? ` · <code>${esc(String(runMatch[1].run_id).slice(0, 8))}</code>` : ""}${runMatch?.[1]?.diagnostics?.execution_stage ? ` · ${esc(runMatch[1].diagnostics.execution_stage)}` : ""}</div>`
        : "";

      let arrowStateCls = "";
      if (effectiveRunEntries.length) {
        if (runBadge?.key === "running") arrowStateCls = " ic-bp-step-arrow-run";
        else if (prevStepRowCls === " ic-bp-step-err" || rowCls === " ic-bp-step-skip") arrowStateCls = rowCls === " ic-bp-step-skip" ? " ic-bp-step-arrow-skip" : " ic-bp-step-arrow-fail";
        else if (prevStepRowCls === " ic-bp-step-pass" || prevStepRowCls === " ic-bp-step-warn") arrowStateCls = " ic-bp-step-arrow-pass";
      }
      prevStepRowCls = rowCls;
      const arrowHtml = (idx > 0 && density !== "compact") ? `<div class="ic-bp-step-arrow${arrowStateCls}">↓</div>` : "";
      return arrowHtml +
        `<div class="ic-bp-step-row${rowCls}${execInspectAttr ? " ic-bp-step-clickable" : ""}${fixIdxAttr ? " ic-bp-step-fixable" : ""}"${execInspectAttr}${fixIdxAttr} title="${esc(tipParts.join("; ") || `${st.app_id}.${st.action_id}`)}">` +
        `<div class="ic-bp-step-main"><span class="ic-with-logo">${stepIcon}<span><strong>${idx + 1}.</strong> ${esc(stepLabel)}</span></span>${stepTechSub}</div>` +
        rightHtml +
        `</div>`;
    }).join("");
    stepsHtml = `<div class="ic-bp-steps">${iterStripHtml}${stepRows}</div>`;
  }

  const techMetaHtml = density === "technical"
    ? `<div class="ic-node-tech-meta">` +
      `<div><code>${esc(bp.blueprint_id || n.id)}</code> · <code>v${esc(ver)}</code>${snap.content_hash ? ` · <code>${esc(String(snap.content_hash).slice(0, 8))}</code>` : ""}</div>` +
      (roles.length ? `<div>Roles: ${roles.slice(0, 3).map((r) => `<code>${esc(r.id)}→${esc((deviceById(roleBindings[r.id])?.alias || roleBindings[r.id] || "unmapped"))}</code>`).join(" ")}</div>` : "") +
      (runEntries.length ? `<div>Steps: ${runEntries.filter(([, v]) => v.state !== "pending").length}/${runEntries.length} done</div>` : "") +
      `</div>`
    : "";

  const bpIcons = (snap.icons && snap.icons.length) ? snap.icons : inferUniqueAppIcons(steps.map((s) => s.app_id));
  const headIconHtml = renderIconSlotGrid(bpIcons, { isBook: false, compact: true });
  const submetaText = density === "compact"
    ? `${stepCount} action${stepCount === 1 ? "" : "s"}${reps > 1 ? ` ×${reps}` : ""}`
    : `Blueprint · v${ver} · ${stepCount} action${stepCount === 1 ? "" : "s"}${reps > 1 ? ` (×${reps})` : ""}${bp.instance_mode === "independent" ? " · Unlinked" : ""}`;
  const pillsHtml = (density !== "compact" || updatePill)
    ? `<div class="ic-bp-pills">${density !== "compact" ? `${rolePills.join("")}${paramPills.join("")}` : ""}${updatePill}</div>`
    : "";
  return `<div class="ic-node ic-node-blueprint${densityCls}${expanded ? " ic-node-bp-expanded" : ""}${bpExecAccentCls}${selCls}${snapCls}${incompleteCls}" tabindex="0" data-node-id="${esc(n.id)}" style="left:${n.x}px;top:${n.y}px">` +
    `<div class="ic-port ic-port-in" data-port="in" data-node="${esc(n.id)}" title="Connect in"></div>` +
    `<div class="ic-bp-head">` +
    `<div class="ic-bp-title-block">${headIconHtml}` +
    `<div><div class="ic-node-title">${esc(n.label)}</div>` +
    `<div class="ic-bp-submeta">${esc(submetaText)}</div></div></div>` +
    `<button type="button" class="ic-bp-toggle-btn" data-bp-toggle="${esc(n.id)}" title="${expanded ? "Collapse blueprint" : "Expand internal actions"}">${expanded ? (density === "compact" ? "▴" : "Expanded ▴") : (density === "compact" ? "▾" : "Collapsed ▾")}</button>` +
    `</div>` +
    pillsHtml +
    stepsHtml +
    techMetaHtml +
    statusHtml +
    `<div class="ic-port ic-port-out" data-port="out" data-node="${esc(n.id)}" title="Drag to connect next"></div>` +
    `</div>`;
}

function effectiveNodeDensity() {
  if (state.nodeDensity === "compact") return "compact";
  if (state.nodeDensity === "technical") return "technical";
  return state.zoom < 0.72 ? "compact" : "detailed";
}

function renderSummarySegmentHtml(node, seg) {
  if (seg.kind === "text") {
    return `<span class="ic-seg-text">${esc(seg.text)}</span>`;
  }
  if (seg.kind === "masked") {
    return `<span class="ic-seg-chip ic-seg-masked" data-seg-origin="masked" aria-label="Masked secret">••••</span>`;
  }
  if (seg.kind === "placeholder" && seg.missing) {
    const f = seg.field || "";
    return `<button type="button" class="ic-seg-missing" data-seg-origin="missing" data-missing-node="${esc(node.id)}" data-missing-field="${esc(f)}" aria-label="${esc(seg.text)}" title="Missing required parameter (${esc(f)}) — click to configure">⚠ ${esc(seg.text)}</button>`;
  }
  if (seg.kind === "placeholder") {
    return `<span class="ic-seg-placeholder">${esc(seg.text)}</span>`;
  }
  const rawOrigin = String(seg.origin || seg.source || "").toLowerCase();
  if (seg.kind === "var" || rawOrigin === "magic" || rawOrigin === "variable") {
    return `<span class="ic-seg-chip ic-seg-var" data-seg-origin="magic" title="Magic Variable"><span aria-hidden="true">✦</span> ${esc(seg.text)}</span>`;
  }
  if (rawOrigin === "inherited" || rawOrigin === "app_profile" || rawOrigin === "device_profile" || rawOrigin === "persona" || rawOrigin === "device_default") {
    return `<span class="ic-seg-chip ic-seg-inherited" data-seg-origin="inherited" title="Inherited from profile"><span aria-hidden="true">↳</span> ${esc(seg.text)}</span>`;
  }
  if (rawOrigin === "scenario" || rawOrigin === "blueprint" || rawOrigin === "scenario_input" || rawOrigin === "blueprint_input") {
    return `<span class="ic-seg-chip ic-seg-scenario" data-seg-origin="${esc(rawOrigin === "blueprint" || rawOrigin === "blueprint_input" ? "blueprint" : "scenario")}" title="Scenario / blueprint input"><span aria-hidden="true">◈</span> ${esc(seg.text)}</span>`;
  }
  return `<span class="ic-seg-chip ic-seg-fixed" data-seg-origin="fixed" title="Fixed literal value">${esc(seg.text)}</span>`;
}

function renderInstructionSummaryHtml(node, density) {
  const rconf = state.lastValidation?.resolved_configs?.[node.id];
  const sum = rconf?.instruction_summary;
  if (!sum) return "";
  const hasCompactPills = Array.isArray(sum.compact_pills) && sum.compact_pills.length > 0;
  const segs = (density === "compact" || hasCompactPills)
    ? (Array.isArray(sum.compact_segments) && sum.compact_segments.length ? sum.compact_segments : sum.segments)
    : sum.segments;
  if (!Array.isArray(segs) || !segs.length) return "";
  const row1 = `<div class="ic-node-summary-row">${segs.map((seg) => renderSummarySegmentHtml(node, seg)).join("")}</div>`;
  const row2 = hasCompactPills
    ? `<div class="ic-node-summary-pills">${sum.compact_pills.map((p) => renderSummarySegmentHtml(node, p)).join("")}</div>`
    : "";
  return `<div class="ic-node-summary">${row1}${row2}</div>`;
}

function renderTechnicalMetaHtml(node, app, runNode = null, stInfo = null) {
  const rconf = state.lastValidation?.resolved_configs?.[node.id];
  const inputs = rconf?.inputs || node.inputs || {};
  const keys = Object.keys(inputs).filter((k) => String(inputs[k] ?? "") !== "");
  const statePair = stInfo?.expected_entry_state || stInfo?.expected_end_state
    ? `${stInfo.expected_entry_state || "?"} → ${stInfo.expected_end_state || "?"}`
    : "";
  const execStage = runNode?.diagnostics?.execution_stage || runNode?.outcome_status || "";
  const runLine = runNode?.run_id || execStage
    ? `<div>${execStage ? `Stage: <code>${esc(execStage)}</code>` : ""}${runNode?.run_id ? ` · <code>${esc(String(runNode.run_id).slice(0, 8))}</code>` : ""}</div>`
    : "";
  return `<div class="ic-node-tech-meta">` +
    `<div><code>${esc(node.app_id || node.kind)}.${esc(node.action_id || "")}</code>${app?.version ? ` · pin <code>v${esc(app.version)}</code>` : ""}</div>` +
    (statePair ? `<div>State: <code>${esc(statePair)}</code></div>` : "") +
    (keys.length ? `<div>Fields: ${keys.slice(0, 4).map((k) => `<code>${esc(k)}</code>`).join(" ")}${keys.length > 4 ? ` +${keys.length - 4}` : ""}</div>` : "") +
    runLine +
  `</div>`;
}

function renderCanvas() {
  $("#logs-btn").hidden = !(state.scenario.id || state.activeRunId || state.lastRunId || state.activeRun);
  const inExecMode = Boolean(state.activeRun);
  $("#app")?.classList.toggle("ic-mode-execution", inExecMode);
  const vp = $("#canvas-viewport");
  vp?.classList.toggle("ic-mode-execution", inExecMode);

  const stage = $("#canvas-stage");
  stage.style.transform = `translate(${state.panX}px, ${state.panY}px) scale(${state.zoom})`;
  const gridStep = 24 * state.zoom;
  vp.style.backgroundSize = `${gridStep}px ${gridStep}px`;
  vp.style.backgroundPosition = `${state.panX}px ${state.panY}px`;
  $("#zoom-reset-btn").textContent = `${Math.round(state.zoom * 100)}%`;
  $("#scenario-name").value = state.scenario.name;
  syncDirtyIndicator();

  const density = effectiveNodeDensity();
  for (const btn of $$("#density-control [data-density]")) {
    const on = btn.dataset.density === state.nodeDensity;
    btn.classList.toggle("ic-seg-active", on);
    btn.setAttribute("aria-pressed", String(on));
  }

  const hasBlueprints = state.scenario.nodes.some((n) => n.kind === "blueprint");
  const expAllBtn = $("#expand-all-bp-btn");
  if (expAllBtn) {
    expAllBtn.hidden = !hasBlueprints;
    const anyCollapsed = state.scenario.nodes.some((n) => n.kind === "blueprint" && !n.blueprint?.expanded);
    expAllBtn.textContent = anyCollapsed ? "Expand all" : "Collapse all";
  }

  // Render Nodes
  const nodeLayer = $("#node-layer");
  const showExecOnCanvas = Boolean(state.activeRun && !isRunHistoricalAgainstCanvas(state.activeRun));
  nodeLayer.innerHTML = state.scenario.nodes.map((n) => {
    const dev = deviceById(n.device_id);
    const app = state.apps[n.app_id];
    const appLabel = app ? app.name : (n.kind === "action" ? n.app_id : n.kind.toUpperCase());
    const phoneLabel = dev ? dev.alias : "No phone";
    const devColor = dev ? dev.color : "#cbd5e1";
    const selCls = state.selectedNodes.has(n.id) ? " ic-selected" : "";
    const snapCls = snapTarget?.nodeId === n.id ? (snapTarget.blocked ? " ic-snap-blocked" : " ic-snap-ready") : "";
    const runNode = showExecOnCanvas ? (state.activeRun?.nodes?.[n.id] || null) : null;
    const testStepRes = (state.activeTest?.step_results || []).find((r) => r.node_id === n.id);
    const issues = state.nodeIssues?.[n.id] || [];
    const incompleteCls = issues.length ? " ic-node-incomplete" : "";
    const stInfo = state.lastValidation?.node_states?.[n.id];
    if (n.kind === "blueprint") {
      return renderBlueprintCanvasNode(n, { selCls, snapCls, incompleteCls, stInfo, density, showExecOnCanvas });
    }
    const densityCls = density === "technical" ? " ic-node-technical" : (density === "detailed" ? " ic-node-detailed" : " ic-node-compact");
    const summaryHtml = renderInstructionSummaryHtml(n, density);
    const techHtml = density === "technical" ? renderTechnicalMetaHtml(n, app, runNode, stInfo) : "";
    let statusHtml = "";
    let execAccentCls = "";
    if (runNode && (runNode.state !== "pending" || state.activeRun)) {
      const ex = deriveExecNodeBadge(runNode);
      execAccentCls = ` ${ex.accentCls}`;
      if (runNode.state === "skipped") execAccentCls += " ic-exec-skipped";
      else if (runNode.state === "cancelled") execAccentCls += " ic-exec-cancelled";
      const revDotHtml = ex.needsConfirmDot
        ? `<span class="ic-review-dot" title="Execution returned — awaiting practitioner confirmation; not independently verified"></span>`
        : "";
      const durSpan = ex.durationText
        ? `<span class="ic-node-exec-dur"${ex.liveStartedAt ? ` data-live-started-at="${esc(ex.liveStartedAt)}"` : ""}>${esc(ex.durationText)}</span>`
        : "";
      const rightSideHtml = (revDotHtml || durSpan)
        ? `<span class="ic-node-exec-right">${revDotHtml}${durSpan}</span>`
        : "";
      statusHtml = `<div class="ic-node-exec-row">` +
        `<button type="button" class="ic-node-status ic-node-exec-btn ${ex.pillCls}" data-inspect-exec-node="${esc(n.id)}" title="${esc(ex.tooltip)}">${execBadgeIconSvg(ex.key)}${esc(ex.label)}</button>` +
        rightSideHtml +
        `</div>`;
    } else if (testStepRes) {
      const cls = testStepRes.status === "passed" ? "ic-st-tested" : (testStepRes.status === "inconclusive" ? "ic-st-stale" : "ic-st-failed");
      const lbl = testStepRes.status === "inconclusive" ? "needs review" : `test: ${testStepRes.status}`;
      statusHtml = `<div class="ic-node-status ${cls}" title="${esc(testStepRes.observation || "")}">${esc(lbl)}</div>`;
    } else if (issues.length) {
      const isStateErr = stInfo && ["incompatible", "prerequisite"].includes(stInfo.state_status);
      const fix = state.nodeFixes?.[n.id];
      const cls = isStateErr ? "ic-st-state" : "ic-st-failed";
      const sum = state.lastValidation?.resolved_configs?.[n.id]?.instruction_summary;
      const fldDef = fix?.field ? (app?.actions?.find((a) => a.id === n.action_id)?.fields || []).find((f) => f.name === fix.field) : null;
      const friendlyFixLbl = fldDef?.presentation?.missing_placeholder || "";
      let lbl = fix?.label || (isStateErr ? "Invalid sequence" : "Missing configuration");
      if (!isStateErr && friendlyFixLbl && /^Fill\s+/i.test(lbl)) lbl = friendlyFixLbl;
      if (lbl === "Configure box") lbl = "Configure action";
      const inlineCoversAllMissing = Boolean(
        !isStateErr && density !== "technical" && summaryHtml && sum?.has_missing &&
        fix?.kind === "configure_node" && fix?.field &&
        Array.isArray(sum.missing_fields) && sum.missing_fields.includes(fix.field) &&
        issues.length <= sum.missing_fields.length
      );
      if (!inlineCoversAllMissing) {
        statusHtml = `<button type="button" class="ic-node-status ic-node-fix-btn ${cls}" data-fix-node="${esc(n.id)}" title="${esc(issues.join("; "))} — Click to resolve">${esc(lbl)}</button>`;
      }
    } else if (state.lastValidation?.logical_valid) {
      const execNode = state.lastValidation?.verification_status;
      const nodeLastSt = state.lastValidation?.latest_execution?.node_states?.[n.id] || "";
      const nodeLastRev = state.lastValidation?.latest_execution?.node_review_outcomes?.[n.id] || "";
      const devOnline = dev ? dev.state === "device" : false;
      const opSt = stInfo?.operational_status || "ready";
      const opMsg = (stInfo?.operational_issues || []).join("; ");
      if (execNode === "stale_test") {
        statusHtml = `<div class="ic-node-status ic-st-stale" title="Material change since last run">Stale</div>`;
      } else if (nodeLastRev === "contradicted") {
        statusHtml = `<div class="ic-node-status ic-st-failed" title="Practitioner review rejected this observed outcome">Review rejected</div>`;
      } else if (nodeLastSt === "failed" || (!nodeLastSt && execNode === "failed")) {
        statusHtml = `<div class="ic-node-status ic-st-failed" title="This activity failed in the latest run — inspect step results or logs">Last run failed</div>`;
      } else if (execNode === "returned_unconfirmed") {
        statusHtml = `<div class="ic-node-status ic-st-returned" title="Runner returned; practitioner confirmation pending">Last run: returned</div>`;
      } else if (execNode === "rejected" || execNode === "contradicted" || execNode === "failed" || execNode === "needs_review") {
        if (nodeLastSt === "passed") {
          statusHtml = `<div class="ic-node-status ic-st-returned" title="This activity returned in the latest run (another step or review requires attention)">Last run: returned</div>`;
        } else if (nodeLastSt === "inconclusive") {
          statusHtml = `<div class="ic-node-status ic-st-needs-review" title="Last run requires practitioner review for this step">Needs review</div>`;
        } else if (nodeLastSt === "skipped" || nodeLastSt === "cancelled") {
          statusHtml = `<div class="ic-node-status ic-st-skipped" title="This activity was not executed in the latest run">Last run: ${esc(nodeLastSt)}</div>`;
        } else if (execNode === "rejected" || execNode === "contradicted") {
          statusHtml = `<div class="ic-node-status ic-st-failed" title="Practitioner review rejected an observed outcome">Review rejected</div>`;
        } else {
          statusHtml = `<div class="ic-node-status ic-st-stale" title="Execution requires review or had uncertain verification">Needs review</div>`;
        }
      } else if (execNode === "verified_passed") {
        statusHtml = `<div class="ic-node-status ic-st-verified" title="Physical execution independently verified">Verified</div>`;
      } else if (execNode === "confirmed_passed") {
        statusHtml = `<div class="ic-node-status ic-st-confirmed" title="Practitioner confirmed observed activity">Confirmed</div>`;
      } else if (!devOnline || opSt === "offline") {
        statusHtml = `<div class="ic-node-status ic-st-offline" title="${esc(opMsg || "Action configured cleanly, but assigned phone is offline")}">Device offline</div>`;
      } else if (opSt === "missing_app") {
        statusHtml = `<div class="ic-node-status ic-st-state" title="${esc(opMsg)}">Missing app</div>`;
      } else if (opSt === "version_drift") {
        statusHtml = `<div class="ic-node-status ic-st-stale" title="${esc(opMsg)}">Version drift</div>`;
      } else if (state.lastValidation?.operational_ready && stInfo?.state_status !== "unknown" && opSt === "ready") {
        statusHtml = `<div class="ic-node-status ic-st-validated" title="Configured and assigned phone is online">Ready to run</div>`;
      } else {
        const reason = opMsg || (stInfo?.state_status === "unknown"
          ? "Configured; state transition unverified offline"
          : "Configured cleanly; operational checks pending (Appium or app verification)");
        statusHtml = `<div class="ic-node-status ic-st-configured" title="${esc(reason)}">Configured</div>`;
      }
    }
    const appIcon = (n.kind === "action" && n.app_id) ? appLogo(n.app_id, 16) : "";
    const repCount = Math.max(1, Number(n.repeat?.count || 1));
    const repDelay = Math.max(0, Number(n.repeat?.delay_ms || 0));
    const repInfo = parseActionRepetition(runNode, repCount);
    const showLiveRep = Boolean(runNode?.state === "running" && repInfo.total > 1);
    const repBadge = showLiveRep
      ? `<span class="ic-node-repeat ic-node-repeat-active" title="Executing repetition ${repInfo.current} of ${repInfo.total}">Rep ${repInfo.current}/${repInfo.total}</span>`
      : (repCount > 1
        ? `<span class="ic-node-repeat" title="Repeats ${repCount} times${repDelay > 0 ? ` (${repDelay} ms between)` : ""}">×${repCount}</span>`
        : "");
    const runningSliverHtml = runNode?.state === "running"
      ? `<div class="ic-node-run-sliver" aria-hidden="true"><div class="ic-node-run-sliver-bar"></div></div>`
      : "";
    const compactHeadIcon = (density === "compact" && appIcon) ? `<span class="ic-node-head-icon">${appIcon}</span>` : "";
    return `<div class="ic-node${densityCls}${execAccentCls}${selCls}${snapCls}${incompleteCls}" tabindex="0" data-node-id="${esc(n.id)}" style="left:${n.x}px;top:${n.y}px;--dev-color:${esc(devColor)}">` +
      `<div class="ic-port ic-port-in" data-port="in" data-node="${esc(n.id)}" title="Connect in"></div>` +
      `<div class="ic-node-head">${compactHeadIcon}<div class="ic-node-title">${esc(n.label)}</div>${repBadge}</div>` +
      `<div class="ic-node-meta"><span class="ic-with-logo">${appIcon}<span>${esc(appLabel)}</span></span>` +
      `<span class="ic-node-phone" data-quick-device="${esc(n.id)}" title="Click to switch phone">${`<span class="ic-dot" style="background-color:${esc(devColor)}"></span>`}${esc(phoneLabel)}</span></div>` +
      summaryHtml +
      techHtml +
      statusHtml +
      runningSliverHtml +
      `<div class="ic-port ic-port-out" data-port="out" data-node="${esc(n.id)}" title="Drag to connect next"></div>` +
      `</div>`;
  }).join("");

  // Measure node boxes & render edges + groups
  const rects = {};
  for (const el of $$(".ic-node", nodeLayer)) {
    rects[el.dataset.nodeId] = {
      x: parseFloat(el.style.left),
      y: parseFloat(el.style.top),
      w: el.offsetWidth,
      h: el.offsetHeight,
    };
  }

  // Render Groups behind nodes
  const grpLayer = $("#group-layer");
  grpLayer.innerHTML = (state.scenario.groups || []).map((g) => {
    const boxes = g.node_ids.map((id) => rects[id]).filter(Boolean);
    if (!boxes.length) return "";
    const minX = Math.min(...boxes.map((b) => b.x)) - 16;
    const minY = Math.min(...boxes.map((b) => b.y)) - 22;
    const maxX = Math.max(...boxes.map((b) => b.x + b.w)) + 16;
    const maxY = Math.max(...boxes.map((b) => b.y + b.h)) + 14;
    return `<div class="ic-group-box" style="left:${minX}px;top:${minY}px;width:${maxX - minX}px;height:${maxY - minY}px">` +
      `<span class="ic-group-label">${esc(g.name)}</span></div>`;
  }).join("");

  renderEdges(rects);
  renderStatusIndicators();
  renderRunOverlayPill();
}

function bezierPath(x1, y1, x2, y2) {
  const dx = Math.max(48, Math.abs(x2 - x1) * 0.5);
  return `M ${x1} ${y1} C ${x1 + dx} ${y1}, ${x2 - dx} ${y2}, ${x2} ${y2}`;
}

function resolveCanvasEndpointExecState(nodeId, srun, edgeRole) {
  if (!srun) return { key: "none", returned: false };
  const canvasNode = state.scenario.nodes.find((n) => n.id === nodeId);
  if (canvasNode?.kind === "blueprint") {
    const prefix = `${nodeId}__`;
    const entries = Object.entries(srun.nodes || {}).filter(([k]) =>
      k === nodeId || k.startsWith(prefix) || srun.node_meta?.[k]?.blueprint_node_id === nodeId
    );
    if (!entries.length) return { key: "pending", returned: false };
    const orderIdx = new Map((srun.ordered_node_ids || []).map((id, i) => [id, i]));
    const ordered = [...entries].sort(([a], [b]) => {
      const ia = orderIdx.has(a) ? orderIdx.get(a) : 999999;
      const ib = orderIdx.has(b) ? orderIdx.get(b) : 999999;
      return ia - ib;
    });
    const derived = ordered.map(([, v]) => ({ rn: v, b: deriveExecNodeBadge(v) }));
    if (derived.some((x) => x.b.key === "running")) {
      return { key: "running", returned: false };
    }
    const failedItem = derived.find((x) => x.b.key === "failed" || x.b.key === "rejected");
    if (failedItem && edgeRole === "from") {
      return { key: failedItem.b.key, returned: false };
    }
    if (edgeRole === "to") {
      const first = derived[0];
      if (!first) return { key: "pending", returned: false };
      return {
        key: first.b.key,
        returned: Boolean(first.rn?.review?.execution_returned || ["passed", "returned", "confirmed", "verified"].includes(first.b.key)),
      };
    }
    const last = derived[derived.length - 1];
    const returned = Boolean(
      last && (last.rn?.review?.execution_returned || ["passed", "returned", "confirmed", "verified"].includes(last.b.key)
      || (last.b.key === "needs_review" && last.rn?.review?.execution_returned !== false))
    );
    return { key: last?.b.key || "pending", returned };
  }
  const rn = srun.nodes?.[nodeId];
  if (!rn) return { key: "pending", returned: false };
  const ex = deriveExecNodeBadge(rn);
  const returned = Boolean(
    rn.review?.execution_returned
    || ["passed", "returned", "confirmed", "verified"].includes(ex.key)
    || (ex.key === "needs_review" && rn.review?.execution_returned !== false && !["skipped", "cancelled", "failed", "pending"].includes(rn.state))
  );
  return { key: ex.key, returned };
}

function renderEdges(rects) {
  const svg = $("#edge-layer");
  const defs = svg.querySelector("defs").outerHTML;
  const srun = (state.activeRun && !isRunHistoricalAgainstCanvas(state.activeRun)) ? state.activeRun : null;
  const edgeEval = new Map();

  const paths = state.scenario.edges.map((e) => {
    const a = rects[e.from];
    const b = rects[e.to];
    if (!a || !b) return "";
    const x1 = a.x + a.w;
    const y1 = a.y + a.h / 2;
    const x2 = b.x;
    const y2 = b.y + b.h / 2;
    const sel = e.id === state.selectedEdgeId;
    const d = bezierPath(x1 + 4000, y1 + 4000, x2 + 4000, y2 + 4000);

    let execCls = "";
    let markerId = sel ? "arrow-active" : "arrow";
    let execMarkerKind = "";
    if (srun) {
      const fromSt = resolveCanvasEndpointExecState(e.from, srun, "from");
      const toSt = resolveCanvasEndpointExecState(e.to, srun, "to");
      const cond = e.condition || "always";
      const upstreamFailed = ["failed", "rejected"].includes(fromSt.key);
      const downstreamStopped = ["skipped", "cancelled", "pending"].includes(toSt.key);
      const downstreamActiveOrDone = !downstreamStopped;
      if (toSt.key === "running" && (fromSt.returned || (cond === "on_failure" && upstreamFailed))) {
        execCls = " ic-edge-exec-run";
        if (!sel) markerId = "arrow-exec-run";
        if (fromSt.returned) execMarkerKind = "tick";
      } else if (upstreamFailed && cond !== "on_failure") {
        execCls = " ic-edge-exec-fail";
        if (!sel) markerId = "arrow-exec-fail";
        execMarkerKind = "break";
      } else if (fromSt.returned && downstreamActiveOrDone) {
        execCls = " ic-edge-exec-pass";
        if (!sel) markerId = "arrow-exec-pass";
        execMarkerKind = "tick";
      } else if (fromSt.key === "needs_review" && downstreamActiveOrDone) {
        execCls = " ic-edge-exec-warn";
        if (!sel) markerId = "arrow-exec-warn";
      } else if (downstreamStopped || ["skipped", "cancelled", "pending"].includes(fromSt.key)) {
        execCls = " ic-edge-exec-dim";
        if (!sel) markerId = "arrow-exec-dim";
      }
    }
    edgeEval.set(e.id, { execMarkerKind });
    return `<path class="ic-edge-path${sel ? " ic-edge-selected" : ""}${execCls}" data-edge-id="${esc(e.id)}" d="${d}" ` +
      `marker-end="url(#${markerId})"></path>`;
  }).join("");

  let wireSvg = "";
  if (wireTemp) {
    const a = rects[wireTemp.fromNode];
    if (a) {
      const x1 = a.x + a.w + 4000;
      const y1 = a.y + a.h / 2 + 4000;
      wireSvg = `<path class="ic-edge-wire" d="${bezierPath(x1, y1, wireTemp.toX + 4000, wireTemp.toY + 4000)}"></path>`;
    }
  }
  svg.innerHTML = defs + paths + wireSvg;

  const badgeLayer = $("#edge-badge-layer");
  if (badgeLayer) {
    badgeLayer.innerHTML = state.scenario.edges.map((e) => {
      const a = rects[e.from];
      const b = rects[e.to];
      if (!a || !b) return "";
      const sel = e.id === state.selectedEdgeId;
      const hasCondBadge = sel || (e.condition && e.condition !== "always");
      const mx = (a.x + a.w + b.x) / 2;
      const my = (a.y + a.h / 2 + b.y + b.h / 2) / 2;
      let htmlOut = "";
      if (hasCondBadge) {
        htmlOut += `<button type="button" class="ic-edge-badge" data-edge-badge="${esc(e.id)}" ` +
          `style="left:${mx}px;top:${my}px" title="Click to cycle condition (${esc(e.condition || "always")})">` +
          `${esc(e.condition || "always")}</button>`;
      }
      const ev = edgeEval.get(e.id);
      if (ev?.execMarkerKind === "tick") {
        const ty = hasCondBadge ? my - 18 : my;
        htmlOut += `<span class="ic-edge-exec-marker ic-edge-exec-tick" data-edge-exec-marker="tick" data-edge-id="${esc(e.id)}" ` +
          `style="left:${mx}px;top:${ty}px" title="Predecessor runner succeeded — flow proceeded to next action (practitioner review remains separate)">` +
          `<svg width="10" height="10" viewBox="0 0 12 12" fill="none" aria-hidden="true"><path d="M2.5 6.3 5 8.8 9.7 3.5" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg></span>`;
      } else if (ev?.execMarkerKind === "break") {
        const ty = hasCondBadge ? my - 18 : my;
        htmlOut += `<span class="ic-edge-exec-marker ic-edge-exec-break" data-edge-exec-marker="break" data-edge-id="${esc(e.id)}" ` +
          `style="left:${mx}px;top:${ty}px" title="Execution halted after upstream failure">` +
          `<svg width="10" height="10" viewBox="0 0 12 12" fill="none" aria-hidden="true"><path d="M3 3 9 9M9 3 3 9" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg></span>`;
      }
      return htmlOut;
    }).join("");
  }
}

function snapshotNodeCardForm(form = $("#node-config-form")) {
  if (!form || !form.dataset.nodeId) return "";
  const pairs = [];
  for (const [k, v] of new FormData(form).entries()) {
    pairs.push([k, String(v)]);
  }
  pairs.sort((a, b) => (a[0] === b[0] ? a[1].localeCompare(b[1]) : a[0].localeCompare(b[0])));
  const overrides = Array.from(form._activeOverrides || []).sort();
  return JSON.stringify({ pairs, overrides });
}

function isNodeCardDirty() {
  const card = $("#node-card");
  const form = $("#node-config-form");
  if (!card || card.hidden || !form || !form.dataset.nodeId || form._initialCardSnapshot === undefined) {
    return false;
  }
  if (form._removedUnavailable && form._removedUnavailable.size > 0) return true;
  return snapshotNodeCardForm(form) !== form._initialCardSnapshot;
}

function syncNodeCardDirtyIndicator() {
  const dirty = isNodeCardDirty();
  const pill = $("#node-card-dirty-pill");
  if (pill) pill.hidden = !dirty;
  if (!dirty) {
    const bar = $("#node-card-dirty-bar");
    if (bar) {
      bar.hidden = true;
      bar.replaceChildren();
    }
  }
}

function captureNodeCardCleanSnapshot() {
  const form = $("#node-config-form");
  if (!form) return;
  form._initialCardSnapshot = snapshotNodeCardForm(form);
  form._afterApplyCallback = null;
  syncNodeCardDirtyIndicator();
}

function closeNodeCard({ restoreFocus = false } = {}) {
  const prevNodeId = state.activeConfigNodeId;
  state.nodeConfigRequest += 1;
  const card = $("#node-card");
  if (card) card.hidden = true;
  const bar = $("#node-card-dirty-bar");
  if (bar) {
    bar.hidden = true;
    bar.replaceChildren();
  }
  const pill = $("#node-card-dirty-pill");
  if (pill) pill.hidden = true;
  const form = $("#node-config-form");
  if (form) {
    delete form._initialCardSnapshot;
    delete form._afterApplyCallback;
  }
  for (const id of ["var-picker-pop", "override-picker-pop", "card-more-pop"]) {
    $(`#${id}`)?.setAttribute("hidden", "");
  }
  $("#node-card-more")?.setAttribute("aria-expanded", "false");
  state.activeConfigNodeId = "";
  if (restoreFocus && prevNodeId) {
    const nodeEl = $(`.ic-node[data-node-id="${CSS.escape(prevNodeId)}"]`);
    nodeEl?.focus();
  }
}

function requestCloseNodeCard(onClosed = null, { force = false, restoreFocus = false } = {}) {
  const card = $("#node-card");
  const form = $("#node-config-form");
  if (!card || card.hidden) {
    if (typeof onClosed === "function") onClosed();
    return;
  }
  if (force || !isNodeCardDirty()) {
    closeNodeCard({ restoreFocus: restoreFocus && typeof onClosed !== "function" });
    if (typeof onClosed === "function") onClosed();
    return;
  }
  const bar = $("#node-card-dirty-bar");
  if (!bar) {
    closeNodeCard({ restoreFocus: restoreFocus && typeof onClosed !== "function" });
    if (typeof onClosed === "function") onClosed();
    return;
  }
  bar.innerHTML =
    `<span>Unapplied action configuration edits. Apply changes or discard them before closing?</span>` +
    `<div class="ic-node-dirty-actions">` +
      `<button type="button" id="node-dirty-keep-btn" class="ic-btn-xs">Keep editing</button>` +
      `<button type="button" id="node-dirty-discard-btn" class="ic-btn-xs ic-pill-danger">Discard edits</button>` +
      `<button type="button" id="node-dirty-apply-btn" class="ic-btn-xs ic-btn-primary-xs">Apply &amp; close</button>` +
    `</div>`;
  bar.hidden = false;
  positionNodeCard(form?.dataset.nodeId || state.activeConfigNodeId);
  $("#node-dirty-keep-btn", bar).onclick = () => {
    bar.hidden = true;
    bar.replaceChildren();
    positionNodeCard(form?.dataset.nodeId || state.activeConfigNodeId);
  };
  $("#node-dirty-discard-btn", bar).onclick = () => {
    closeNodeCard({ restoreFocus: restoreFocus && typeof onClosed !== "function" });
    if (typeof onClosed === "function") onClosed();
  };
  $("#node-dirty-apply-btn", bar).onclick = () => {
    if (!form) return;
    form._afterApplyCallback = typeof onClosed === "function" ? onClosed : null;
    form._restoreFocusOnApply = Boolean(restoreFocus && typeof onClosed !== "function");
    form.requestSubmit();
  };
  $("#node-dirty-keep-btn", bar)?.focus();
}

function positionNodeCard(nodeId) {
  const card = $("#node-card");
  const vp = $("#canvas-viewport");
  if (!card || !vp) return;
  const vpRect = vp.getBoundingClientRect();
  const topBar = $(".ic-top-controls");
  let minTop = 64;
  if (topBar) minTop = Math.max(minTop, Math.round(topBar.getBoundingClientRect().bottom - vpRect.top + 8));
  const nodeEl = $(`.ic-node[data-node-id="${CSS.escape(nodeId)}"]`);
  card.style.maxHeight = `${Math.max(220, Math.round(vpRect.height - minTop - 16))}px`;
  const cardW = Math.max(280, Math.min(vpRect.width - 28, card.offsetWidth || 340));
  const cardH = Math.max(150, Math.min(vpRect.height - minTop - 16, card.offsetHeight || 220));
  let left = Math.max(14, (vpRect.width - cardW) / 2);
  let top = Math.max(76, minTop);
  if (nodeEl) {
    const nRect = nodeEl.getBoundingClientRect();
    const relRight = nRect.right - vpRect.left;
    const relLeft = nRect.left - vpRect.left;
    const relTop = nRect.top - vpRect.top;
    const relBottom = nRect.bottom - vpRect.top;
    if (vpRect.width - relRight >= cardW + 20) {
      left = relRight + 12;
      top = Math.max(minTop, Math.min(vpRect.height - cardH - 16, relTop - 10));
    } else if (relLeft >= cardW + 20) {
      left = relLeft - cardW - 12;
      top = Math.max(minTop, Math.min(vpRect.height - cardH - 16, relTop - 10));
    } else {
      left = Math.max(14, Math.min(vpRect.width - cardW - 14, relLeft));
      top = relBottom + 10;
      if (top + cardH > vpRect.height - 14 && relTop - cardH - 12 >= minTop) {
        top = relTop - cardH - 12;
      }
    }
  }
  const finalLeft = Math.round(Math.max(14, Math.min(vpRect.width - cardW - 14, left)));
  const finalTop = Math.round(Math.max(minTop, Math.min(vpRect.height - cardH - 14, top)));
  card.style.left = `${finalLeft}px`;
  card.style.top = `${finalTop}px`;
  card.style.maxHeight = `${Math.max(180, Math.round(vpRect.height - finalTop - 14))}px`;
}

function clientTypeCompatible(sourceType, targetKind, fullTokenOnly = true) {
  if (sourceType === "none") return { ok: false, reason: "Does not expose an output." };
  if (!fullTokenOnly) {
    if (["text", "multiline"].includes(targetKind)) return { ok: true, reason: "" };
    if (targetKind === "url" && ["string", "url", "integer", "scalar_field"].includes(sourceType)) return { ok: true, reason: "" };
    return { ok: false, reason: `Cannot interpolate into ${targetKind}.` };
  }
  if (["text", "multiline"].includes(targetKind)) return { ok: true, reason: "" };
  if (targetKind === "url") return ["url", "string", "scalar_field"].includes(sourceType) ? { ok: true, reason: "" } : { ok: false, reason: `Incompatible (${sourceType} → URL)` };
  if (targetKind === "integer") return ["integer", "scalar_field"].includes(sourceType) ? { ok: true, reason: "" } : { ok: false, reason: `Incompatible (${sourceType} → integer)` };
  if (targetKind === "number") return ["integer", "number", "scalar_field"].includes(sourceType) ? { ok: true, reason: "" } : { ok: false, reason: `Incompatible (${sourceType} → number)` };
  if (targetKind === "boolean") return ["boolean", "scalar_field"].includes(sourceType) ? { ok: true, reason: "" } : { ok: false, reason: `Incompatible (${sourceType} → boolean)` };
  if (targetKind === "choice") return ["string", "scalar_field"].includes(sourceType) ? { ok: true, reason: "" } : { ok: false, reason: `Incompatible (${sourceType} → choice)` };
  if (targetKind === "json") return ["json", "list", "string", "scalar_field"].includes(sourceType) ? { ok: true, reason: "" } : { ok: false, reason: `Incompatible (${sourceType} → JSON)` };
  return { ok: true, reason: "" };
}

const FILE_LIKE_FIELDS = new Set([
  "attachment", "attachment_path", "file_path", "source_path", "destination_path",
  "gpx_file", "media_path", "filename", "filenames", "folder_path",
  "directory_name", "photo_dir_name",
]);

function isFileLikeField(fieldName, appId = "") {
  if (fieldName === "destination") return appId !== "google_maps";
  return FILE_LIKE_FIELDS.has(fieldName);
}

function autosizeTokenInput(inp) {
  if (!inp || inp.tagName === "SELECT") return;
  if (inp.tagName === "TEXTAREA") {
    const valLen = (inp.value || inp.placeholder || "").length;
    inp.style.width = `${Math.max(16, Math.min(34, valLen + 2))}ch`;
    inp.rows = (inp.value || "").includes("\n") || valLen > 34 ? 2 : 1;
    return;
  }
  const txt = inp.value || inp.placeholder || "";
  const isNum = inp.inputMode === "numeric" || inp.inputMode === "decimal";
  const isUrl = inp.inputMode === "url";
  const minW = isNum ? 2.4 : isUrl ? 18 : 11;
  const maxW = isNum ? 10 : 32;
  inp.style.width = `${Math.max(minW, Math.min(maxW, txt.length + 1.6))}ch`;
}

function describeFieldSource(bareName, val, resolved, isRequired = false) {
  const s = String(val ?? "").trim();
  if (/^\{\{node\.[^}]+\}\}$/.test(s) || /^\{\{peer\.[^}]+\}\}$/.test(s)) {
    return { kind: "magic", icon: "✦", label: "Magic Var", cls: "ic-src-magic", title: "Magic Variable (upstream output or peer device)" };
  }
  if (/^\{\{bp_in\.[^}]+\}\}$/.test(s)) {
    return { kind: "scenario", icon: "◈", label: "Blueprint", cls: "ic-src-scenario", title: "Blueprint parameter" };
  }
  if (/^\{\{[^}]+\}\}$/.test(s)) {
    return { kind: "scenario", icon: "◈", label: "Scenario", cls: "ic-src-scenario", title: "Scenario / generated token" };
  }
  const src = resolved?.sources?.[`in:${bareName}`];
  const eff = resolved?.inputs?.[bareName] ?? "";
  const inheritedSources = [
    "app_profile", "device_profile", "persona", "persona_handle",
    "device_account", "recipient", "device_default", "schema_default", "scenario_default",
  ];
  if (s !== "" && src && inheritedSources.includes(src.source) && s === String(eff)) {
    return { kind: "inherited", icon: "↳", label: "Inherited", cls: "ic-src-inherited", title: src.label || "Inherited from profile" };
  }
  if (s === "" && isRequired && !eff) {
    return { kind: "missing", icon: "⚠", label: "Missing", cls: "ic-src-missing", title: "Required parameter missing" };
  }
  if (s === "" && src && inheritedSources.includes(src.source) && eff) {
    return { kind: "inherited", icon: "↳", label: "Inherited", cls: "ic-src-inherited", title: src.label || "Inherited from profile" };
  }
  return { kind: "fixed", icon: "✎", label: "Fixed", cls: "ic-src-fixed", title: "Fixed literal value" };
}

function formatMagicVarInfo(rawVal, varInfo) {
  const m = String(rawVal || "").trim().match(/^\{\{([a-zA-Z0-9_.-]+)\}\}$/);
  if (!m) return null;
  const tok = m[1];
  const nodeMatch = tok.match(/^node\.([a-zA-Z0-9_-]+)\.output(?:\.([a-zA-Z0-9_.-]+))?$/);
  if (nodeMatch) {
    const srcId = nodeMatch[1];
    const sub = nodeMatch[2] || "";
    const n = state.scenario.nodes.find((item) => item.id === srcId);
    const up = (varInfo?.upstream_outputs || []).find((u) => u.node_id === srcId);
    const eo = sub && Array.isArray(up?.exposed_outputs) ? up.exposed_outputs.find((o) => o.name === sub) : null;
    const actLbl = up?.label || n?.label || srcId;
    const outLbl = eo?.label || (sub ? sub : (up?.output_label || "Output"));
    return {
      text: `${actLbl} → ${outLbl}`,
      tag: "Magic Var",
      cssClass: "ic-sc-token-var",
      title: `Previous action output (${tok})`,
    };
  }
  const peerMatch = tok.match(/^peer\.([a-zA-Z0-9_-]+)\.(.+)$/);
  if (peerMatch) {
    const peerVar = (varInfo?.connected_device_variables || []).find((c) => c.token === tok);
    const devAlias = peerVar?.device_alias || deviceById(peerMatch[1])?.alias || peerMatch[1];
    return {
      text: peerVar?.label || `${devAlias} · ${peerMatch[2]}`,
      tag: "Peer",
      cssClass: "ic-sc-token-var",
      title: `${peerVar?.description || tok} ({{${tok}}})`,
    };
  }
  const ctx = (varInfo?.context_variables || []).find((c) => c.token === tok);
  const isGen = ctx?.source_group === "generated" || tok === "rand_int" || tok === "rand_text";
  return {
    text: ctx?.label || tok,
    tag: isGen ? "Generated" : "Scenario",
    cssClass: isGen ? "ic-sc-token-gen" : "ic-sc-token-var",
    title: `${ctx?.description || tok} ({{${tok}}})`,
  };
}

function syncMagicVarDisplay(wrap, varInfo) {
  if (!wrap) return;
  const inp = $(".ic-sc-token-input", wrap);
  const badge = $(".ic-sc-var-badge", wrap);
  if (!inp || !badge) return;
  const val = inp.value.trim();
  const info = formatMagicVarInfo(val, varInfo);
  const defVal = wrap.dataset.defaultVal ?? "";
  wrap.classList.toggle("ic-sc-token-empty", val === "");
  wrap.classList.toggle("ic-sc-token-override", Boolean(val && defVal !== "" && val !== defVal && !info));
  wrap.classList.remove("ic-sc-token-var", "ic-sc-token-gen");
  autosizeTokenInput(inp);
  if (info && inp !== document.activeElement) {
    wrap.classList.add(info.cssClass);
    const tagEl = $(".ic-sc-var-kind-tag", badge);
    if (tagEl) tagEl.textContent = info.tag;
    $(".ic-sc-var-text", badge).textContent = info.text;
    badge.title = info.title;
    badge.hidden = false;
    inp.hidden = true;
  } else {
    if (info) wrap.classList.add(info.cssClass);
    badge.hidden = true;
    inp.hidden = false;
  }
}

function openVariablePicker(anchorBtn, fieldName, fieldKind, resolved, appId = "") {
  const vpop = $("#var-picker-pop");
  const vp = $("#canvas-viewport");
  if (!vpop || !vp) return;
  vpop._returnFocusEl = anchorBtn || null;
  const varInfo = resolved?.variables || { upstream_outputs: [], unavailable_upstream: [], context_variables: [], connected_device_variables: [] };
  const suggestions = resolved?.recipient_suggestions || [];
  const form = $("#node-config-form");
  const targetInput = $(`[name="${CSS.escape(fieldName)}"]`, form);
  if (!targetInput) return;
  const wrap = targetInput.closest(".ic-sc-token-wrap");
  const defVal = wrap?.dataset.defaultVal || "";
  const bareName = fieldName.replace(/^(in:|bp_param:|sess:)/, "");
  const avail = resolved?.available_sources?.[bareName] || null;
  const fixedAvail = avail?.fixed?.available !== false;
  const inhAvail = avail?.inherited;
  const scenAvail = avail?.scenario_input?.available !== false;
  const magicAvail = avail ? avail.magic_variable?.available !== false : true;
  const bpAvail = Boolean(avail?.blueprint_input?.available);

  const insertToken = (valToInsert, asLiteral = false) => {
    targetInput.value = asLiteral ? valToInsert : `{{${valToInsert}}}`;
    targetInput.dispatchEvent(new Event("input", { bubbles: true }));
    syncMagicVarDisplay(wrap, varInfo);
    vpop.hidden = true;
  };

  let html = "";
  if (fixedAvail) {
    html += `<div class="ic-var-sec-title">Fixed value</div><div class="ic-var-chips">` +
      `<button type="button" class="ic-btn-xs" data-vp-edit-literal="1">Type custom value</button>` +
      (defVal !== "" ? `<button type="button" class="ic-btn-xs" data-vp-literal="${esc(defVal)}">Default (${esc(defVal)})</button>` : "") +
      `</div>`;
  }

  // 1. Inherited Profile Value
  const profileTokens = (varInfo.context_variables || []).filter((c) => c.source_group === "profile");
  const hasRecipientSuggestions = suggestions.length > 0 && RECIPIENT_FIELDS.has(bareName);
  if (inhAvail?.available || profileTokens.length || hasRecipientSuggestions) {
    html += `<div class="ic-var-sec-title">Inherited Profile Value</div>`;
    if (inhAvail?.available) {
      html += `<button type="button" class="ic-var-item" data-vp-restore-inherited="${esc(inhAvail.preview || "")}" title="${esc(inhAvail.source_label || "Inherited profile default")}">` +
        `<div class="ic-var-item-top"><strong>↳ Restore inherited (${esc(inhAvail.preview)})</strong><span class="ic-var-type">${esc(inhAvail.source_label || "Inherited")}</span></div>` +
      `</button>`;
    }
    if (hasRecipientSuggestions) {
      const assignedId = state.scenario.nodes.find((n) => n.id === state.activeConfigNodeId)?.device_id || "";
      const other = suggestions.filter((s) => s.kind !== "approved_contact" && s.device_id !== assignedId);
      const local = suggestions.filter((s) => s.kind === "approved_contact" || s.device_id === assignedId);
      const chips = (list) => list.map((s) =>
        `<button type="button" class="ic-btn-xs" data-vp-literal="${esc(s.value)}" title="${esc(s.device_alias || "")}">${esc(s.value)}</button>`
      ).join("");
      if (local.length) html += `<div class="ic-var-chips">${chips(local)}</div>`;
      if (other.length) html += `<div class="ic-muted" style="padding:2px 7px;">Other devices:</div><div class="ic-var-chips">${chips(other)}</div>`;
    }
    for (const cv of profileTokens) {
      const compat = clientTypeCompatible(cv.type, fieldKind, true);
      const dis = !compat.ok || !cv.configured;
      html += `<button type="button" class="ic-var-item" data-vp-token="${esc(cv.token)}" title="${esc(cv.description)}"${dis ? " disabled" : ""}>` +
        `<div class="ic-var-item-top"><span>${esc(cv.label)}</span><span class="ic-var-type">Profile</span></div>` +
        `${!cv.configured ? `<div class="ic-var-err">Configure in device/app profile first</div>` : (!compat.ok ? `<div class="ic-var-err">${esc(compat.reason)}</div>` : (cv.preview ? `<div class="ic-muted">Current: ${esc(cv.preview)}</div>` : ""))}` +
      `</button>`;
    }
  }

  // 2. Connected Devices & Personas
  const peerVars = varInfo.connected_device_variables || [];
  if (peerVars.length && scenAvail) {
    const sortedPeers = [...peerVars].sort((a, b) => Number(b.is_other_device) - Number(a.is_other_device));
    html += `<div class="ic-var-sec-title">Connected Devices &amp; Personas</div>`;
    for (const pv of sortedPeers) {
      const compat = clientTypeCompatible(pv.type || "string", fieldKind, true);
      const statusBadge = pv.online ? "Online" : "Offline";
      html += `<button type="button" class="ic-var-item" data-vp-token="${esc(pv.token)}" title="${esc(pv.description)}"${compat.ok ? "" : " disabled"}>` +
        `<div class="ic-var-item-top"><strong>${esc(pv.label)}</strong><span class="ic-var-type">${esc(statusBadge)}</span></div>` +
        `<div class="ic-muted">${pv.persona_name ? `Persona: ${esc(pv.persona_name)} · ` : ""}Value: <code>${esc(pv.preview)}</code></div>` +
        `${!compat.ok ? `<div class="ic-var-err">${esc(compat.reason)}</div>` : ""}` +
      `</button>`;
    }
  }

  // 3. Magic Variables — Upstream Action Outputs
  const ups = varInfo.upstream_outputs || [];
  const unavailUps = varInfo.unavailable_upstream || [];
  html += `<div class="ic-var-sec-title">Magic Variables — Upstream Action Outputs</div>`;
  if (!magicAvail && !ups.length && !unavailUps.length) {
    html += `<div class="ic-muted" style="padding:4px 7px;">No upstream action outputs available for this parameter.</div>`;
  } else if (!ups.length && !unavailUps.length) {
    html += `<div class="ic-muted" style="padding:4px 7px;">Connect a preceding action to pass its output here.</div>`;
  } else {
    for (const u of ups) {
      if (Array.isArray(u.exposed_outputs) && u.exposed_outputs.length > 0) {
        for (const eo of u.exposed_outputs) {
          const eoName = eo.name || "";
          const eoToken = eo.token || (eoName ? `node.${u.node_id}.output.${eoName}` : u.token);
          const eoType = eo.output_type || eo.type || u.output_type || "string";
          const eoLocalFile = Boolean(eo.device_local_file ?? u.device_local_file);
          const xdevBlocked = u.cross_device && eoLocalFile && isFileLikeField(bareName, appId);
          const compat = xdevBlocked
            ? { ok: false, reason: `Local file stays on ${u.device_alias || "source phone"} and cannot transfer across phones.` }
            : clientTypeCompatible(eoType, fieldKind, true);
          const warnNote = compat.ok && (u.branch_status === "conditional" || eo.nullable || u.nullable)
            ? `<div class="ic-var-warn">Conditional/nullable branch — fails explicitly if unavailable.</div>`
            : "";
          const errNote = !compat.ok ? `<div class="ic-var-err">${esc(compat.reason)}</div>` : "";
          const outTitle = `${u.label} → ${eo.label || eoName || "Output"}`;
          html += `<button type="button" class="ic-var-item" data-vp-token="${esc(eoToken)}" title="${esc(eo.description || u.output_description || eoToken)}"${compat.ok ? "" : " disabled"}>
            <div class="ic-var-item-top"><strong>${esc(outTitle)}</strong><span class="ic-var-type">${esc(eoType)}</span></div>
            <div class="ic-muted ic-with-logo">${u.app_id ? appLogo(u.app_id, 14) : ""}<span>${esc(u.app_name)} · ${esc(u.device_alias || "Phone")}</span></div>
            ${warnNote}${errNote}
          </button>`;
        }
        continue;
      }
      const xdevBlocked = u.cross_device && u.device_local_file && isFileLikeField(bareName, appId);
      const compat = xdevBlocked
        ? { ok: false, reason: `Local file stays on ${u.device_alias || "source phone"} and cannot transfer across phones.` }
        : clientTypeCompatible(u.output_type, fieldKind, true);
      const warnNote = compat.ok && (u.branch_status === "conditional" || u.nullable)
        ? `<div class="ic-var-warn">Conditional/nullable branch — fails explicitly if unavailable.</div>`
        : "";
      const errNote = !compat.ok ? `<div class="ic-var-err">${esc(compat.reason)}</div>` : "";
      const outTitle = `${u.label} → ${u.output_label || "Output"}`;
      html += `<button type="button" class="ic-var-item" data-vp-token="${esc(u.token)}" title="${esc(u.output_description || u.token)}"${compat.ok ? "" : " disabled"}>
        <div class="ic-var-item-top"><strong>${esc(outTitle)}</strong><span class="ic-var-type">${esc(u.output_type || "Output")}</span></div>
        <div class="ic-muted ic-with-logo">${u.app_id ? appLogo(u.app_id, 14) : ""}<span>${esc(u.app_name)} · ${esc(u.device_alias || "Phone")}</span></div>
        ${warnNote}${errNote}
      </button>`;
      if (u.subfields_allowed && !xdevBlocked) {
        const subCompat = clientTypeCompatible("scalar_field", fieldKind, true);
        if (subCompat.ok) {
          const knownKeys = u.output_fields || [];
          if (knownKeys.length) {
            html += `<div class="ic-var-chips">` + knownKeys.map((k) =>
              `<button type="button" class="ic-btn-xs" data-vp-token="node.${esc(u.node_id)}.output.${esc(k)}">${esc(k)}</button>`
            ).join("") + `</div>`;
          }
          html += `<div class="ic-var-subrow">
            <input type="text" placeholder="Custom field name" data-vp-subinput="${esc(u.node_id)}">
            <button type="button" class="ic-btn-xs" data-vp-subbtn="${esc(u.node_id)}">Use field</button>
          </div>`;
        }
      }
    }
    for (const nu of unavailUps) {
      html += `<button type="button" class="ic-var-item" disabled>
        <div class="ic-var-item-top"><span>${esc(nu.label)}</span><span class="ic-var-type">Unavailable</span></div>
        <div class="ic-var-err">${esc(nu.reason || "Non-returning actions cannot be used.")}</div>
      </button>`;
    }
  }

  // 4. Scenario / Blueprint Parameters & Generated
  if (scenAvail) {
    const scenVars = (varInfo.context_variables || []).filter((c) => c.source_group === "scenario");
    const genVars = (varInfo.context_variables || []).filter((c) => c.source_group === "generated");
    const renderVarGroup = (title, list, tagLabel) => {
      if (!list.length) return "";
      let s = `<div class="ic-var-sec-title">${title}</div>`;
      for (const cv of list) {
        const compat = clientTypeCompatible(cv.type, fieldKind, true);
        const uncfg = cv.configured ? "" : "Configure in device/app profile first";
        const dis = !compat.ok || !cv.configured;
        s += `<button type="button" class="ic-var-item" data-vp-token="${esc(cv.token)}" title="${esc(cv.description)}"${dis ? " disabled" : ""}>
          <div class="ic-var-item-top"><span>${esc(cv.label)}</span><span class="ic-var-type">${tagLabel}</span></div>
          ${uncfg ? `<div class="ic-var-err">${esc(uncfg)}</div>` : (!compat.ok ? `<div class="ic-var-err">${esc(compat.reason)}</div>` : (cv.preview && !cv.preview.startsWith("(") ? `<div class="ic-muted">Current: ${esc(cv.preview)}</div>` : `<div class="ic-muted">${esc(cv.description)}</div>`))}
        </button>`;
      }
      return s;
    };
    if (bpAvail) {
      html += `<div class="ic-var-sec-title">Blueprint Parameters</div>` +
        `<button type="button" class="ic-var-item" data-vp-token="bp_in.${esc(bareName)}">` +
          `<div class="ic-var-item-top"><strong>Expose as blueprint input</strong><span class="ic-var-type">Blueprint</span></div>` +
          `<div class="ic-muted">Insert <code>{{bp_in.${esc(bareName)}}}</code></div>` +
        `</button>`;
    }
    html += renderVarGroup("Scenario / Blueprint Parameters &amp; Context", scenVars, "Scenario");
    html += renderVarGroup("Generated values", genVars, "Generated");
  }

  vpop.innerHTML = html;
  vpop.onclick = (ev) => {
    ev.stopPropagation();
    if (ev.target.closest("[data-vp-edit-literal]")) {
      vpop.hidden = true;
      const badge = wrap ? $(".ic-sc-var-badge", wrap) : null;
      if (badge) badge.hidden = true;
      targetInput.hidden = false;
      targetInput.focus();
      targetInput.select?.();
      return;
    }
    const restInh = ev.target.closest("[data-vp-restore-inherited]");
    if (restInh) {
      if (form?._resolvedContext) {
        form._resolvedContext.inputs = {
          ...(form._resolvedContext.inputs || {}),
          [bareName]: restInh.dataset.vpRestoreInherited,
        };
        form._resolvedContext.sources = {
          ...(form._resolvedContext.sources || {}),
          [`in:${bareName}`]: {
            source: inhAvail?.source || "app_profile",
            label: inhAvail?.source_label || "Inherited from profile",
          },
        };
      }
      if (wrap) {
        wrap.dataset.restoredInherited = "1";
        wrap.dataset.restoredValue = restInh.dataset.vpRestoreInherited;
      }
      insertToken(restInh.dataset.vpRestoreInherited, true);
      form?._syncAllSourceChips?.();
      return;
    }
    const lit = ev.target.closest("[data-vp-literal]");
    if (lit) { insertToken(lit.dataset.vpLiteral, true); return; }
    const tokBtn = ev.target.closest("[data-vp-token]");
    if (tokBtn && !tokBtn.disabled) { insertToken(tokBtn.dataset.vpToken, false); return; }
    const subBtn = ev.target.closest("[data-vp-subbtn]");
    if (subBtn) {
      const subNid = subBtn.dataset.vpSubbtn;
      const key = ($(`[data-vp-subinput="${CSS.escape(subNid)}"]`, vpop)?.value || "").trim().replace(/[^a-zA-Z0-9_.-]/g, "");
      if (key) insertToken(`node.${subNid}.output.${key}`, false);
    }
  };

  const bRect = anchorBtn.getBoundingClientRect();
  const vpRect = vp.getBoundingClientRect();
  vpop.hidden = false;
  const popW = 310;
  const left = Math.max(12, Math.min(vpRect.width - popW - 12, bRect.right - vpRect.left - popW + 24));
  let top = bRect.bottom - vpRect.top + 4;
  if (top + 280 > vpRect.height) top = Math.max(60, bRect.top - vpRect.top - 290);
  vpop.style.left = `${Math.round(left)}px`;
  vpop.style.top = `${Math.round(top)}px`;
}

async function refreshBlueprintLibrary() {
  try {
    const lib = await api("blueprints");
    state.blueprintBooks = lib.books || [];
    state.blueprints = lib.blueprints || [];
    renderInventory();
  } catch { /* ignore */ }
}

function _resolveBlockPreviewSteps(n) {
  if (n.kind !== "blueprint") return [n];
  const snap = n.blueprint?.pinned_snapshot;
  if (!snap || !Array.isArray(snap.steps) || !snap.steps.length) return [];
  const reps = Math.max(1, Math.min(50, Number(n.blueprint?.repetitions || 1)));
  const roleBindings = n.blueprint?.role_bindings || {};
  const paramDefs = snap.exposed_params || [];
  const rawParamVals = n.blueprint?.param_values || {};
  const effParams = {};
  for (const p of paramDefs) {
    const v = rawParamVals[p.name];
    effParams[p.name] = (v !== undefined && String(v).trim() !== "") ? String(v) : String(p.default ?? "");
  }
  for (const [k, v] of Object.entries(rawParamVals)) {
    if (!(k in effParams)) effParams[k] = String(v);
  }
  const out = [];
  for (let rep = 1; rep <= reps; rep++) {
    for (const st of snap.steps) {
      const expId = reps === 1 ? `${n.id}__${st.id}` : `${n.id}__r${rep}__${st.id}`;
      const stInputs = { ...(st.inputs || {}) };
      for (const p of paramDefs) {
        const pval = effParams[p.name] ?? "";
        for (const b of (p.bindings || [])) {
          if (b.step_id === st.id && (b.target || "inputs") === "inputs" && b.field) {
            stInputs[b.field] = pval;
          }
        }
      }
      for (const [k, val] of Object.entries(stInputs)) {
        let s = String(val);
        s = s.replace(/\{\{bp_in\.([a-zA-Z0-9_.-]+)\}\}/g, (m, pn) => (pn in effParams ? effParams[pn] : m));
        stInputs[k] = s;
      }
      out.push({
        id: expId,
        app_id: st.app_id || "",
        action_id: st.action_id || "",
        label: st.label || st.action_id || "Action",
        device_id: roleBindings[st.role_id] || n.device_id || "",
        target_device_id: st.target_role_id ? (roleBindings[st.target_role_id] || "") : "",
        inputs: stInputs,
      });
    }
  }
  return out;
}

function openSaveBlueprintModal() {
  if (!state.scenario.nodes.length) {
    toast("Add actions to the canvas before saving as a blueprint.", true);
    return;
  }
  const selIds = state.selectedNodes.size > 0
    ? Array.from(state.selectedNodes)
    : state.scenario.nodes.map((n) => n.id);
  const subNodes = state.scenario.nodes.filter((n) => selIds.includes(n.id));
  const resolvedNodes = subNodes.flatMap(_resolveBlockPreviewSteps);
  if (!resolvedNodes.length) {
    toast("Selected blocks contain no resolvable actions to save as a blueprint.", true);
    return;
  }
  const devIds = [];
  for (const n of resolvedNodes) {
    if (n.device_id && !devIds.includes(n.device_id)) devIds.push(n.device_id);
    if (n.target_device_id && !devIds.includes(n.target_device_id)) devIds.push(n.target_device_id);
  }
  const defaultRoleName = (idx, did) => {
    if (devIds.length === 2) return idx === 0 ? "sender" : "recipient";
    const dev = deviceById(did);
    return idx === 0 ? "primary" : (dev ? dev.alias : `device_${idx + 1}`);
  };
  const roleInputsHtml = devIds.map((did, idx) => {
    const dev = deviceById(did);
    return `<div class="ic-field"><label>Role for ${esc(dev?.alias || did || "Unassigned")}</label>` +
      `<input type="text" data-savebp-role="${esc(did)}" value="${esc(defaultRoleName(idx, did))}"></div>`;
  }).join("");

  const paramCands = [];
  const outCands = [];
  for (const n of resolvedNodes) {
    const app = state.apps[n.app_id];
    const act = app?.actions.find((a) => a.id === n.action_id);
    for (const f of (act?.fields || [])) {
      const val = String(n.inputs?.[f.name] ?? "");
      if (val.includes("{{step.") || val.includes("{{node.")) continue;
      if (f.required || val.trim() !== "") {
        paramCands.push({
          key: `${n.id}:${f.name}`,
          label: `${n.label} → ${f.presentation?.display_name || f.label}`,
          val,
          checked: Boolean(f.required || val.trim() !== ""),
        });
      }
    }
    if (act?.output?.has_output) {
      outCands.push({
        nodeId: n.id,
        label: `${n.label} → ${act.output.label || act.output.return_type}`,
      });
    }
  }

  const iconApps = inferUniqueAppIcons(resolvedNodes.map((n) => n.app_id));
  const bookOpts = renderBookOptionsHtml(state.currentBookId || "");
  const defaultName = subNodes.length === state.scenario.nodes.length && state.scenario.name !== "Untitled scenario"
    ? state.scenario.name
    : (subNodes.length === 2 && subNodes.every((n) => n.kind === "blueprint")
      ? `${subNodes[0].label} + ${subNodes[1].label}`
      : `${subNodes[0]?.label || "Scenario"} blueprint`);
  const blockNote = subNodes.some((n) => n.kind === "blueprint")
    ? `${resolvedNodes.length} resolved action${resolvedNodes.length === 1 ? "" : "s"} from ${subNodes.length} selected block${subNodes.length === 1 ? "" : "s"}`
    : `${resolvedNodes.length} action${resolvedNodes.length === 1 ? "" : "s"}`;

  const isPartialSelection = state.selectedNodes.size > 0 && state.selectedNodes.size < state.scenario.nodes.length;
  const scopeNote = isPartialSelection
    ? `Extracting ${state.selectedNodes.size} of ${state.scenario.nodes.length} canvas nodes (selected subgraph)`
    : (state.selectedNodes.size ? "selected subgraph" : "full canvas");

  $("#aux-dialog-title").textContent = "Save as blueprint";
  $("#aux-dialog-body").innerHTML = `
    <p class="ic-muted" style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;">
      <span>Saving ${blockNote} (${esc(scopeNote)}) as a parameterised, device-independent blueprint.</span>
      ${isPartialSelection ? `<button type="button" id="savebp-extract-all-btn" class="ic-btn-xs">Extract all ${state.scenario.nodes.length} nodes</button>` : ""}
    </p>
    <div style="display:grid;grid-template-columns:1fr 120px;gap:8px;">
      <div class="ic-field"><label>Blueprint name *</label><input id="savebp-name" type="text" value="${esc(defaultName)}"></div>
      <div class="ic-field"><label>Version</label><input id="savebp-ver" type="text" value="1.0"></div>
    </div>
    <div class="ic-field">
      <label>Blueprint icons (up to 4 — suggested from actions, click slot to change)</label>
      <div id="savebp-icon-picker"></div>
    </div>
    <div class="ic-field">
      <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;">
        <label for="savebp-book">Save to location</label>
        <button type="button" id="savebp-newbook-toggle" class="ic-btn-xs">+ New book</button>
      </div>
      <select id="savebp-book">${bookOpts}</select>
    </div>
    <div id="savebp-newbook-panel" class="ic-bp-card-section" hidden>
      <div class="ic-field"><label>New blueprint book name *</label><input id="savebp-newbook-name" type="text" placeholder="e.g. Firefox"></div>
      <div class="ic-field"><label>Book icon</label><div id="savebp-newbook-icon-picker"></div></div>
    </div>
    <div class="ic-field"><label>Description</label><textarea id="savebp-desc" rows="2" placeholder="What experimental sequence does this blueprint capture?"></textarea></div>
    ${roleInputsHtml}
    ${paramCands.length ? `<div class="ic-field"><label>Exposed configurable parameters</label><div class="ic-bp-list">${paramCands.map((c) =>
      `<label class="ic-field-inline"><input type="checkbox" data-savebp-param="${esc(c.key)}"${c.checked ? " checked" : ""}> <span>${esc(c.label)}</span>${c.val ? ` <code class="ic-muted">${esc(c.val)}</code>` : ""}</label>`
    ).join("")}</div></div>` : ""}
    ${outCands.length ? `<div class="ic-field"><label>Exposed Magic Variable outputs</label><div class="ic-bp-list">${outCands.map((o) =>
      `<label class="ic-field-inline"><input type="checkbox" data-savebp-out="${esc(o.nodeId)}" checked> <span>${esc(o.label)}</span></label>`
    ).join("")}</div></div>` : ""}
    <div class="ic-dialog-actions">
      <button type="button" id="savebp-submit-btn" class="ic-pill ic-pill-run">Save blueprint</button>
    </div>
  `;
  const bpIconState = mountIconSlotPicker($("#savebp-icon-picker"), iconApps);
  const newBookIconState = mountIconSlotPicker($("#savebp-newbook-icon-picker"), iconApps.length ? [iconApps[0]] : ["book"]);
  $("#savebp-newbook-toggle").onclick = () => {
    const pan = $("#savebp-newbook-panel");
    const open = !pan.hidden;
    pan.hidden = open;
    $("#savebp-newbook-toggle").textContent = open ? "+ New book" : "Cancel new book";
    if (!open) $("#savebp-newbook-name").focus();
  };
  $("#aux-dialog").showModal();
  if ($("#savebp-extract-all-btn")) {
    $("#savebp-extract-all-btn").onclick = () => {
      state.selectedNodes.clear();
      openSaveBlueprintModal();
    };
  }
  $("#savebp-name")?.focus();
  $("#savebp-submit-btn").onclick = async () => {
    const name = String($("#savebp-name").value || "").trim();
    if (!name) { toast("Blueprint name is required.", true); return; }
    const roleLabels = {};
    for (const inp of $$("[data-savebp-role]", $("#aux-dialog-body"))) {
      roleLabels[inp.dataset.savebpRole] = String(inp.value || "").trim() || "Device";
    }
    const exposedParamKeys = $$("[data-savebp-param]:checked", $("#aux-dialog-body")).map((el) => el.dataset.savebpParam);
    const exposedOutputNodeIds = $$("[data-savebp-out]:checked", $("#aux-dialog-body")).map((el) => el.dataset.savebpOut);
    const creatingNewBook = !$("#savebp-newbook-panel").hidden;
    const newBookName = creatingNewBook ? String($("#savebp-newbook-name").value || "").trim() : "";
    if (creatingNewBook && !newBookName) {
      toast("Enter a name for the new blueprint book.", true);
      return;
    }
    try {
      const saved = await api("blueprints/from-scenario", {
        scenario: state.scenario,
        selected_node_ids: selIds,
        name,
        description: String($("#savebp-desc").value || "").trim(),
        book_id: creatingNewBook ? "" : String($("#savebp-book").value || ""),
        new_book: creatingNewBook ? {
          name: newBookName,
          icons: newBookIconState.getIcons(),
          parent_book_id: state.currentBookId || "",
        } : null,
        icons: bpIconState.getIcons(),
        version: String($("#savebp-ver").value || "1.0").trim() || "1.0",
        exposed_param_keys: exposedParamKeys,
        exposed_output_node_ids: exposedOutputNodeIds,
        role_labels: roleLabels,
        save: true,
      });
      if (saved.book_id) state.currentBookId = saved.book_id;
      await refreshBlueprintLibrary();
      $("#aux-dialog").close();
      switchInventoryTab("blueprints");
      playSound("interface", "save");
      toast(`Saved blueprint '${saved.name}' v${saved.version}.`);
    } catch (err) {
      toast(err.message, true);
    }
  };
}

function mountIconSlotPicker(container, initialIcons = ["blueprint"]) {
  let slots = [...(Array.isArray(initialIcons) && initialIcons.length ? initialIcons : ["blueprint"]).slice(0, 4)];
  while (slots.length < 4) slots.push("");
  let activeSlot = 0;
  let paletteOpen = false;

  const render = () => {
    const slotBtns = slots.map((ic, idx) =>
      `<button type="button" class="ic-icon-slot-btn${activeSlot === idx ? " ic-slot-active" : ""}" data-icon-slot="${idx}" title="${ic ? `Slot ${idx + 1}: ${ic} (click to change)` : `Empty icon slot ${idx + 1}`}">` +
      (ic ? appLogo(ic, 24) : `<span class="ic-muted" style="font-size:14px;">+</span>`) +
      `</button>`
    ).join("");
    const paletteHtml = paletteOpen ? (
      `<div class="ic-icon-palette">` +
      `<button type="button" class="ic-icon-pick-btn" data-pick-icon="" title="Clear slot">Clear slot</button>` +
      libraryIconOptions().map((opt) =>
        `<button type="button" class="ic-icon-pick-btn" data-pick-icon="${esc(opt.id)}">${appLogo(opt.id, 16)}<span>${esc(opt.label)}</span></button>`
      ).join("") +
      `</div>`
    ) : "";
    container.innerHTML = `<div class="ic-icon-slots-row">${slotBtns}<button type="button" class="ic-btn-xs" data-toggle-palette="1">${paletteOpen ? "Hide icons" : "Choose icons"}</button></div>${paletteHtml}`;
  };

  container.addEventListener("click", (e) => {
    const slotBtn = e.target.closest("[data-icon-slot]");
    if (slotBtn) {
      activeSlot = Number(slotBtn.dataset.iconSlot);
      paletteOpen = true;
      render();
      return;
    }
    if (e.target.closest("[data-toggle-palette]")) {
      paletteOpen = !paletteOpen;
      render();
      return;
    }
    const pick = e.target.closest("[data-pick-icon]");
    if (pick) {
      slots[activeSlot] = pick.dataset.pickIcon || "";
      if (slots[activeSlot] && activeSlot < 3 && !slots[activeSlot + 1]) activeSlot += 1;
      render();
    }
  });
  render();
  return {
    getIcons: () => {
      const clean = [];
      for (const s of slots) {
        if (s && !clean.includes(s)) clean.push(s);
      }
      return clean;
    },
  };
}

function openBookModal(book = null, { parentBookId = state.currentBookId } = {}) {
  const isEdit = Boolean(book);
  const initParent = isEdit ? (book.parent_book_id || "") : (parentBookId || "");
  const initIcons = isEdit && book.icons?.length ? book.icons : ["book"];
  $("#aux-dialog-title").textContent = isEdit ? `Edit blueprint book — ${book.name}` : "New blueprint book";
  $("#aux-dialog-body").innerHTML = `
    <p class="ic-muted">Blueprint books organise reusable blueprints and nested books visually in the library without affecting experimental behaviour.</p>
    <div class="ic-field"><label>Book name *</label><input id="book-modal-name" type="text" value="${esc(isEdit ? book.name : "")}" placeholder="e.g. Firefox"></div>
    <div class="ic-field"><label>Parent book / library location</label><select id="book-modal-parent">${renderBookOptionsHtml(initParent, isEdit ? book.id : "")}</select></div>
    <div class="ic-field"><label>Book icons (choose app logo or book icon, up to 4)</label><div id="book-modal-icons"></div></div>
    <div class="ic-field"><label>Description</label><textarea id="book-modal-desc" rows="2" placeholder="Optional note about what goes in this book...">${esc(isEdit ? (book.description || "") : "")}</textarea></div>
    <div class="ic-dialog-actions" style="justify-content:${isEdit ? "space-between" : "flex-end"};">
      ${isEdit ? `<button type="button" id="book-modal-del-btn" class="ic-btn-xs ic-btn-danger">Delete book</button>` : ""}
      <button type="button" id="book-modal-save-btn" class="ic-pill ic-pill-run">${isEdit ? "Save book" : "Create blueprint book"}</button>
    </div>
  `;
  const iconState = mountIconSlotPicker($("#book-modal-icons"), initIcons);
  $("#aux-dialog").showModal();
  $("#book-modal-name").focus();
  $("#book-modal-save-btn").onclick = async () => {
    const name = String($("#book-modal-name").value || "").trim();
    if (!name) { toast("Enter a blueprint book name.", true); return; }
    try {
      const icons = iconState.getIcons();
      const saved = await api("blueprint-books", {
        id: isEdit ? book.id : "",
        name,
        parent_book_id: String($("#book-modal-parent").value || ""),
        icons: icons.length ? icons : ["book"],
        description: String($("#book-modal-desc").value || "").trim(),
      });
      await refreshBlueprintLibrary();
      $("#aux-dialog").close();
      switchInventoryTab("blueprints");
      toast(`${isEdit ? "Updated" : "Created"} blueprint book '${saved.name}'.`);
    } catch (err) {
      toast(err.message, true);
    }
  };
  if (isEdit) {
    $("#book-modal-del-btn").onclick = async () => {
      const msg = `Delete blueprint book '${book.name}'?\n\nBlueprints and nested books inside it will safely return to the parent library, and existing scenario instances remain pinned and intact.`;
      if (!window.confirm(msg)) return;
      try {
        await api(`blueprint-books/${encodeURIComponent(book.id)}/delete`, { mode: "move_children" });
        if (state.currentBookId === book.id) state.currentBookId = book.parent_book_id || "";
        await refreshBlueprintLibrary();
        $("#aux-dialog").close();
        toast(`Deleted book '${book.name}' (contents moved to parent library).`);
      } catch (err) {
        toast(err.message, true);
      }
    };
  }
}

async function openInspectBlueprintModal(bpId) {
  let bp;
  try {
    bp = await api(`blueprints/${encodeURIComponent(bpId)}`);
  } catch (err) {
    toast(err.message, true);
    return;
  }
  const initIcons = (bp.icons && bp.icons.length) ? bp.icons : inferUniqueAppIcons((bp.steps || []).map((s) => s.app_id));
  $("#aux-dialog-title").textContent = `${bp.name} (v${bp.version})`;
  $("#aux-dialog-body").innerHTML = `
    <p class="ic-muted">Pinned hash: <code>${esc((bp.content_hash || "").slice(0, 14))}</code> · Rev ${Number(bp.revision || 1)}. Renaming, re-iconing, or moving preserves experimental logic and existing scenario instances.</p>
    <div class="ic-field"><label>Blueprint name *</label><input id="insp-bp-name" type="text" value="${esc(bp.name)}"></div>
    <div class="ic-field"><label>Icons (up to 4 app logos)</label><div id="insp-bp-icons"></div></div>
    <div class="ic-field"><label>Book location</label><select id="insp-bp-book">${renderBookOptionsHtml(bp.book_id || "")}</select></div>
    <div class="ic-field"><label>Internal actions (${(bp.steps || []).length})</label>
      <div class="ic-bp-steps" style="margin-top:4px;">${(bp.steps || []).map((st, idx) =>
        `<div class="ic-bp-step-row"><span><strong>${idx + 1}.</strong> ${esc(st.label || st.action_id)}</span><span class="ic-muted ic-with-logo">${appLogo(st.app_id, 14)}<span>${esc(st.app_id)} · ${esc(st.role_id)}</span></span></div>`
      ).join("")}</div>
    </div>
    <div class="ic-dialog-actions" style="justify-content:space-between;flex-wrap:wrap;gap:6px;">
      <div style="display:flex;gap:6px;flex-wrap:wrap;">
        <button type="button" id="insp-bp-dup-btn" class="ic-pill">Duplicate</button>
        <button type="button" id="insp-bp-exp-btn" class="ic-pill">Export</button>
        <button type="button" id="insp-bp-del-btn" class="ic-btn-xs ic-btn-danger">Delete</button>
      </div>
      <div style="display:flex;gap:6px;">
        <button type="button" id="insp-bp-place-btn" class="ic-pill">Add to canvas</button>
        <button type="button" id="insp-bp-save-btn" class="ic-pill ic-pill-run">Save details</button>
      </div>
    </div>
  `;
  const iconState = mountIconSlotPicker($("#insp-bp-icons"), initIcons);
  $("#aux-dialog").showModal();

  $("#insp-bp-save-btn").onclick = async () => {
    const newName = String($("#insp-bp-name").value || "").trim();
    if (!newName) { toast("Blueprint name is required.", true); return; }
    const targetBook = String($("#insp-bp-book").value || "");
    try {
      await api(`blueprints/${encodeURIComponent(bp.id)}/meta`, {
        name: newName,
        icons: iconState.getIcons(),
      });
      if (targetBook !== (bp.book_id || "")) {
        await api(`blueprints/${encodeURIComponent(bp.id)}/move`, { book_id: targetBook });
      }
      await refreshBlueprintLibrary();
      $("#aux-dialog").close();
      toast(`Updated '${newName}'.`);
    } catch (err) {
      toast(err.message, true);
    }
  };
  $("#insp-bp-dup-btn").onclick = async () => {
    try {
      const dup = await api(`blueprints/${encodeURIComponent(bp.id)}/duplicate`, {});
      await refreshBlueprintLibrary();
      $("#aux-dialog").close();
      toast(`Duplicated blueprint '${dup.name}'.`);
    } catch (err) {
      toast(err.message, true);
    }
  };
  $("#insp-bp-exp-btn").onclick = () => {
    void openExportBlueprintModal(bp.id, 0);
  };
  $("#insp-bp-place-btn").onclick = () => {
    if (guardMatchingRunOverlayEdit("add blueprint node")) return;
    const rect = $("#canvas-viewport").getBoundingClientRect();
    const offset = (state.scenario.nodes.length % 5) * 28;
    const pt = screenToCanvas(rect.left + rect.width * 0.40 + offset, rect.top + rect.height * 0.38 + offset);
    spawnBlueprintNode(bp, pt.x, pt.y);
    $("#aux-dialog").close();
  };
  $("#insp-bp-del-btn").onclick = async () => {
    if (!window.confirm(`Delete library blueprint '${bp.name}'? Pinned scenario instances on existing canvases will not be affected.`)) return;
    try {
      await api(`blueprints/${encodeURIComponent(bp.id)}/delete`, {});
      await refreshBlueprintLibrary();
      $("#aux-dialog").close();
      toast(`Deleted blueprint '${bp.name}'.`);
    } catch (err) {
      toast(err.message, true);
    }
  };
}

async function openExportBlueprintModal(bpId, revision = 0) {
  try {
    const data = await api(`blueprints/${encodeURIComponent(bpId)}/export${revision ? `?revision=${revision}` : ""}`);
    const jsonTxt = JSON.stringify(data.package, null, 2);
    $("#aux-dialog-title").textContent = `Export blueprint — ${data.package.blueprint.name}`;
    $("#aux-dialog-body").innerHTML = `
      <p class="ic-muted">Portable PUMA Blueprint (<code>${esc(data.package.format || data.package.schema || "puma-blueprint-v1")}</code>). Embedded secrets and <code>writes_authorized</code> flags are stripped on export.</p>
      <div class="ic-field"><label>Portable blueprint string (Factorio-style)</label>
        <textarea id="exp-bp-string" class="ic-bp-string-box" rows="3" readonly>${esc(data.blueprint_string)}</textarea>
      </div>
      <div class="ic-dialog-actions" style="justify-content:flex-start;">
        <button type="button" id="exp-bp-copy-btn" class="ic-pill">Copy string</button>
        <button type="button" id="exp-bp-dl-btn" class="ic-pill ic-pill-run">Download .json</button>
      </div>
      <details class="ic-step-details"><summary>JSON package preview</summary><pre class="ic-log-pre" style="max-height:220px;">${esc(jsonTxt)}</pre></details>
    `;
    $("#aux-dialog").showModal();
    $("#exp-bp-copy-btn").onclick = async () => {
      try { await navigator.clipboard.writeText(data.blueprint_string); } catch { /* ok */ }
      toast("Copied PUMABP1 blueprint string.");
    };
    $("#exp-bp-dl-btn").onclick = () => {
      const blob = new Blob([jsonTxt], { type: "application/json" });
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = `${(data.package.blueprint.name || "blueprint").replace(/[^a-z0-9_-]/gi, "_")}-v${data.package.blueprint.version}.puma-bp.json`;
      a.click();
    };
  } catch (err) {
    toast(err.message, true);
  }
}

function openImportBlueprintModal() {
  const bookOpts = renderBookOptionsHtml(state.currentBookId || "");
  $("#aux-dialog-title").textContent = "Import blueprint";
  $("#aux-dialog-body").innerHTML = `
    <p class="ic-muted">Paste a <code>PUMABP1:...</code> blueprint string or a <code>puma-blueprint-v1</code> JSON package. Embedded write authorisations are automatically stripped for safety.</p>
    <section class="ic-form-section">
      <div class="ic-field"><label>Target blueprint book</label><select id="imp-bp-book">${bookOpts}</select></div>
      <div class="ic-field"><label>Blueprint string or JSON</label><textarea id="imp-bp-payload" class="ic-bp-string-box" rows="6" placeholder="PUMABP1:... or { &quot;schema&quot;: &quot;puma-blueprint-v1&quot;, ... }"></textarea></div>
      <div class="ic-field"><label>Or load .json file</label><input id="imp-bp-file" type="file" accept=".json,application/json"></div>
      <div id="imp-bp-warn" class="ic-fail-banner" hidden></div>
      <div class="ic-dialog-actions">
        <button type="button" id="imp-bp-submit-btn" class="ic-pill ic-pill-run">Import blueprint</button>
      </div>
    </section>
  `;
  $("#aux-dialog").showModal();
  $("#imp-bp-file").onchange = async (ev) => {
    const f = ev.target.files?.[0];
    if (f) $("#imp-bp-payload").value = await f.text();
  };
  $("#imp-bp-submit-btn").onclick = async () => {
    const raw = String($("#imp-bp-payload").value || "").trim();
    if (!raw) { toast("Paste a blueprint string or JSON first.", true); return; }
    let payload = raw;
    if (raw.startsWith("{")) {
      try { payload = JSON.parse(raw); } catch (e) { toast(`Invalid JSON: ${e.message}`, true); return; }
    }
    try {
      const res = await api("blueprints/import", { payload, book_id: String($("#imp-bp-book").value || "") });
      await refreshBlueprintLibrary();
      switchInventoryTab("blueprints");
      $("#aux-dialog").close();
      const extra = res.stripped_authorisations ? " (stripped embedded writes_authorized for safety review)" : "";
      toast(`Imported blueprint '${res.blueprint.name}'${extra}.`);
    } catch (err) {
      const wb = $("#imp-bp-warn");
      if (wb) { wb.textContent = err.message; wb.hidden = false; }
    }
  };
}

async function openBlueprintDiffModal(nodeId) {
  const node = state.scenario.nodes.find((n) => n.id === nodeId && n.kind === "blueprint");
  if (!node?.blueprint) return;
  const bpId = node.blueprint.blueprint_id;
  try {
    const diff = await api(`blueprints/${encodeURIComponent(bpId)}/diff`, { pinned_snapshot: node.blueprint.pinned_snapshot || {} });
    $("#aux-dialog-title").textContent = `${node.label} — Blueprint version update`;
    $("#aux-dialog-body").innerHTML = `
      <p class="ic-muted">Comparing pinned instance snapshot against the latest saved library revision.</p>
      <table class="ic-inh-table">
        <tbody>
          <tr><td><strong>Pinned version</strong></td><td>v${esc(diff.pinned_version)} (rev ${diff.pinned_revision}) · <code>${esc((diff.pinned_hash || "").slice(0, 12))}</code></td></tr>
          <tr><td><strong>Latest library</strong></td><td>v${esc(diff.latest_version)} (rev ${diff.latest_revision}) · <code>${esc((diff.latest_hash || "").slice(0, 12))}</code></td></tr>
          <tr><td><strong>Summary</strong></td><td>${esc((diff.summary || []).join("; ") || "Up to date")}</td></tr>
        </tbody>
      </table>
      ${diff.added_steps?.length ? `<div class="ic-field"><label>Added actions</label><div>${diff.added_steps.map((s) => `<code>${esc(s)}</code>`).join(", ")}</div></div>` : ""}
      ${diff.removed_steps?.length ? `<div class="ic-field"><label>Removed actions</label><div>${diff.removed_steps.map((s) => `<code>${esc(s)}</code>`).join(", ")}</div></div>` : ""}
      ${diff.added_params?.length ? `<div class="ic-field"><label>New parameters</label><div>${diff.added_params.map((s) => `<code>${esc(s)}</code>`).join(", ")}</div></div>` : ""}
      <div class="ic-dialog-actions">
        <button type="button" id="bp-diff-cancel" class="ic-btn-xs">Keep pinned v${esc(diff.pinned_version)}</button>
        ${diff.has_update ? `<button type="button" id="bp-diff-upgrade" class="ic-pill ic-pill-run">Upgrade to v${esc(diff.latest_version)}</button>` : ""}
      </div>
    `;
    $("#aux-dialog").showModal();
    $("#bp-diff-cancel").onclick = () => $("#aux-dialog").close();
    $("#bp-diff-upgrade")?.addEventListener("click", async () => {
      try {
        const updatedScn = await api("scenarios/upgrade-blueprint", { scenario: state.scenario, node_id: nodeId });
        snapshotHistory();
        state.scenario = updatedScn;
        $("#aux-dialog").close();
        closeNodeCard();
        renderCanvas();
        scheduleValidation(20);
        toast(`Upgraded '${node.label}' to latest blueprint snapshot.`);
      } catch (err) { toast(err.message, true); }
    });
  } catch (err) {
    toast(err.message, true);
  }
}

function getBlueprintParamMeta(p, snap) {
  const pm = p?.presentation || {};
  let choices = (Array.isArray(p?.choices) && p.choices.length ? p.choices : (Array.isArray(pm.choices) ? pm.choices : [])) || [];
  let minimum = p?.minimum;
  let maximum = p?.maximum;
  const steps = snap?.steps || [];
  if ((!choices.length || minimum === undefined || maximum === undefined) && Array.isArray(p?.bindings)) {
    for (const b of p.bindings) {
      const st = steps.find((s) => s.id === b.step_id);
      if (!st) continue;
      const act = state.apps[st.app_id]?.actions?.find((a) => a.id === st.action_id);
      const fld = act?.fields?.find((f) => f.name === b.field);
      if (!fld) continue;
      if (!choices.length) {
        choices = (Array.isArray(fld.choices) && fld.choices.length ? fld.choices : fld.presentation?.choices) || [];
      }
      if (minimum === undefined && fld.minimum !== undefined) minimum = fld.minimum;
      if (maximum === undefined && fld.maximum !== undefined) maximum = fld.maximum;
    }
  }
  return { choices, minimum, maximum };
}

const SENSITIVE_PARAM_RE = /(password|passcode|cookie|secret|token|credential|auth|(^|_)pin($|_)|(^|_)key($|_))/i;

function _clonePreservedValue(val) {
  if (val === null || typeof val !== "object") return val;
  try {
    return JSON.parse(JSON.stringify(val));
  } catch {
    return val;
  }
}

function _formatPreservedParamValue(name, val) {
  if (SENSITIVE_PARAM_RE.test(String(name || ""))) return "[REDACTED]";
  if (typeof val === "string") return val;
  try {
    return JSON.stringify(val);
  } catch {
    return String(val);
  }
}

function renderUnavailableParamsHtml(entries) {
  if (!Array.isArray(entries) || !entries.length) return "";
  const rows = entries.map((item) => {
    const token = `${item.bucket}:${item.key}`;
    const shownVal = _formatPreservedParamValue(item.key, item.value);
    const scopeTag = item.bucket === "sess"
      ? `<span class="ic-unavail-scope">Session</span>`
      : (item.bucket === "bp_param" ? `<span class="ic-unavail-scope">Blueprint</span>` : "");
    return `<div class="ic-unavail-row" data-unavail-row="${esc(token)}">` +
      `<div class="ic-unavail-main">` +
        `<div class="ic-unavail-key"><code>${esc(item.key)}</code>${scopeTag}</div>` +
        `<div class="ic-unavail-val" title="${esc(shownVal)}">${esc(shownVal)}</div>` +
      `</div>` +
      `<button type="button" class="ic-btn-xs ic-unavail-rm" data-remove-unavail="${esc(token)}" aria-label="Remove unavailable parameter ${esc(item.key)}">Remove</button>` +
    `</div>`;
  }).join("");
  return `<div class="ic-unavail-params" role="region" aria-label="Unavailable parameters">` +
    `<div class="ic-unavail-head">Unavailable parameters</div>` +
    `<div class="ic-unavail-note">This parameter is not supported by the current action catalogue. Its saved value has been preserved.</div>` +
    `<div class="ic-unavail-list">${rows}</div>` +
  `</div>`;
}

function bindUnavailableParamRemoval(form) {
  form._removedUnavailable = new Set();
  for (const btn of $$("[data-remove-unavail]", form)) {
    btn.addEventListener("click", () => {
      const token = btn.dataset.removeUnavail || "";
      if (!token) return;
      const keyName = token.replace(/^(in|sess|bp_param):/, "");
      const ok = window.confirm(
        `Remove unavailable parameter "${keyName}"? Its preserved value will be permanently deleted when you click Apply.`
      );
      if (!ok) return;
      form._removedUnavailable.add(token);
      btn.closest("[data-unavail-row]")?.remove();
      const box = $(".ic-unavail-params", form);
      if (box && !$$("[data-unavail-row]", box).length) {
        box.remove();
      }
      syncNodeCardDirtyIndicator();
    });
  }
}

function renderBlueprintNodeConfigCard(node, resolved, opts = {}) {
  const bp = node.blueprint || {};
  const snap = bp.pinned_snapshot || {};
  const steps = snap.steps || [];
  const roles = snap.roles || [];
  const exposedParams = snap.exposed_params || [];
  const roleBindings = bp.role_bindings || {};
  const pvals = bp.param_values || {};
  const scnDef = state.scenario.defaults || {};
  const pol = resolved?.policies || {};
  const ver = bp.version || snap.version || "1.0";
  const rev = Number(bp.revision || snap.revision || 1);
  const reps = Math.max(1, Number(bp.repetitions || 1));
  const updateInfo = state.lastValidation?.blueprint_updates?.[node.id];

  const formatBpRunCount = (rCount) => {
    const nReps = Math.max(1, Number(rCount || 1));
    return nReps > 1
      ? `${steps.length} × ${nReps} = ${steps.length * nReps} runs`
      : `${steps.length} action${steps.length === 1 ? "" : "s"}`;
  };

  $("#node-card-badge").innerHTML = `<span class="ic-with-logo">${appLogo("blueprint", 20)}<span>Blueprint v${esc(ver)} · r${rev}</span></span>`;
  $("#node-card-title").textContent = node.label;
  const outPill = $("#node-card-out-pill");
  if (outPill) {
    outPill.textContent = formatBpRunCount(reps);
    outPill.className = "ic-sc-out-pill ic-sc-out-none";
    outPill.hidden = false;
  }

  const rolesHtml = roles.map((r) => {
    const curDid = roleBindings[r.id] || "";
    const curDev = deviceById(curDid);
    const devOpts = `<option value="">Map device…</option>` + state.devices.map((d) =>
      `<option value="${esc(d.id)}"${d.id === curDid ? " selected" : ""}>${esc(d.alias)} (${esc(d.state === "device" ? "online" : "offline")})</option>`
    ).join("");
    const dotCls = curDev?.state === "device" ? "ic-dot-ok" : "ic-dot-off";
    return `<div class="ic-sc-token-row">` +
      `<span class="ic-sc-token-lbl" title="${esc((r.required_apps || []).join(", "))}">${esc(r.label || r.id)}</span>` +
      `<span class="ic-sc-phone-pill"><span class="ic-node-dot ${dotCls}"></span><select name="bp_role:${esc(r.id)}" aria-label="Role ${esc(r.label || r.id)}">${devOpts}</select></span>` +
      `</div>`;
  }).join("");

  const deriveParamScopeLabel = (p) => {
    if (p.scope_label) return String(p.scope_label);
    const bindings = Array.isArray(p.bindings) ? p.bindings : [];
    const seen = new Set();
    const labels = [];
    for (const b of bindings) {
      const idx = steps.findIndex((s) => s.id === b.step_id);
      if (idx < 0) continue;
      const st = steps[idx];
      const app = state.apps[st.app_id];
      const appName = app ? inventoryAppName(app) : (st.app_id || "");
      const actObj = app?.actions?.find((a) => a.id === st.action_id);
      const stepLbl = st.label || actObj?.label || st.action_id || "";
      const txt = [`Step ${idx + 1}`, appName, stepLbl].filter(Boolean).join(" · ");
      if (txt && !seen.has(txt)) {
        seen.add(txt);
        labels.push(txt);
      }
    }
    if (!labels.length) return "";
    if (labels.length === 1) return labels[0];
    return labels.length <= 2 ? labels.join(" · ") : `${labels[0]} (+${labels.length - 1})`;
  };

  const bpSuggestions = resolved?.recipient_suggestions || [];
  const paramsHtml = exposedParams.map((p) => {
    const curVal = Object.prototype.hasOwnProperty.call(pvals, p.name) ? String(pvals[p.name] ?? "") : String(p.default ?? "");
    const fkind = p.kind || "text";
    const { choices } = getBlueprintParamMeta(p, snap);
    const scopeLbl = deriveParamScopeLabel(p);
    const scopeHtml = scopeLbl ? `<span class="ic-bp-param-scope" title="${esc(scopeLbl)}">${esc(scopeLbl)}</span>` : "";
    if (fkind === "choice" || choices.length > 0) {
      const cleanDef = String(p.default ?? "").replace(/^['"]|['"]$/g, "");
      const defChoice = choices.find((c) => String(c.value) === cleanDef || String(c.label) === cleanDef);
      const unsetLabel = defChoice ? `${defChoice.label} (default)` : (cleanDef || "Select…");
      const hasCustomCur = curVal !== "" && !choices.some((c) => String(c.value) === String(curVal));
      const optsHtml = `<option value="">${esc(unsetLabel)}</option>` +
        choices.map((c) => `<option value="${esc(c.value)}"${String(curVal) === String(c.value) ? " selected" : ""}>${esc(c.label)}</option>`).join("") +
        (hasCustomCur ? `<option value="${esc(curVal)}" selected>${esc(curVal)}</option>` : "");
      return `<div class="ic-sc-token-row">` +
        `<span class="ic-sc-token-lbl">${esc(p.label || p.name)}${p.required ? " *" : ""}${scopeHtml}</span>` +
        `<span class="ic-sc-token-wrap${curVal ? "" : " ic-sc-token-empty"}" data-field-wrap="bp_param:${esc(p.name)}" data-field-kind="${esc(fkind)}" data-default-val="${esc(String(p.default || ""))}">` +
        `<select class="ic-sc-token-select" name="bp_param:${esc(p.name)}" aria-label="${esc(p.label || p.name)}">${optsHtml}</select>` +
        `</span></div>`;
    }
    const mode = fkind === "url" ? "url" : fkind === "integer" ? "numeric" : fkind === "number" ? "decimal" : "text";
    const ph = p.placeholder || `Enter ${String(p.label || p.name).toLowerCase()}`;
    const listAttr = bpSuggestions.length && RECIPIENT_FIELDS.has(p.name) ? ` list="ic-recipient-suggestions"` : "";
    return `<div class="ic-sc-token-row">` +
      `<span class="ic-sc-token-lbl">${esc(p.label || p.name)}${p.required ? " *" : ""}${scopeHtml}</span>` +
      `<span class="ic-sc-token-wrap${curVal ? "" : " ic-sc-token-empty"}" data-field-wrap="bp_param:${esc(p.name)}" data-field-kind="${esc(fkind)}" data-default-val="${esc(String(p.default || ""))}">` +
      `<input type="text" class="ic-sc-token-input" inputmode="${mode}" name="bp_param:${esc(p.name)}" value="${esc(curVal)}" placeholder="${esc(ph)}"${listAttr} aria-label="${esc(p.label || p.name)}">` +
      `<span class="ic-sc-var-badge" hidden><span class="ic-sc-var-kind-tag"></span><span class="ic-sc-var-text"></span><button type="button" class="ic-sc-var-clear" data-clear-var="bp_param:${esc(p.name)}" title="Remove variable">×</button></span>` +
      `<button type="button" class="ic-sc-var-btn" data-open-var="bp_param:${esc(p.name)}" data-var-kind="${esc(fkind)}" title="Insert Magic Variable">{x}</button>` +
      `</span></div>`;
  }).join("");

  const needsWriteAuth = (snap.steps || []).some((st) => {
    const appDef = state.apps[st.app_id];
    return (appDef?.session_fields || []).some((f) => f.name === "writes_authorized");
  }) && !scnDef.writes_authorized;

  const activeOverrides = new Set(node.overrides || []);
  const ovrCount = activeOverrides.size;
  const delayMs = Math.max(0, Number(bp.delay_between_ms || 0));

  const bpIssues = state.nodeIssues?.[node.id] || [];
  const bpStepStates = state.lastValidation?.blueprint_step_states?.[node.id] || [];
  const affectedStepNotes = bpStepStates
    .filter((s) => (s.issues || []).length || (s.operational_status && s.operational_status !== "ready"))
    .map((s, idx) => `• ${s.label}: ${s.short_badge || (s.issues || [])[0] || (s.operational_issues || [])[0] || "needs attention"}`);
  const bpIssueBanner = bpIssues.length
    ? `<div class="ic-bp-card-issues"><strong>${bpIssues.length} validation issue${bpIssues.length === 1 ? "" : "s"}:</strong>${bpIssues.map((m) => `<div>• ${esc(m)}</div>`).join("")}${affectedStepNotes.length ? `<div class="ic-muted" style="margin-top:2px;">Affected steps: ${esc(affectedStepNotes.join(" · "))}</div>` : ""}</div>`
    : "";

  const bpSuggestionList = bpSuggestions.length
    ? `<datalist id="ic-recipient-suggestions">${bpSuggestions.map((s) => `<option value="${esc(s.value)}"></option>`).join("")}</datalist>`
    : "";
  const exposedNameSet = new Set(exposedParams.map((p) => p.name));
  const bpUnavailableEntries = Object.entries(pvals)
    .filter(([k, v]) => !exposedNameSet.has(k) && v !== undefined)
    .map(([k, v]) => ({ bucket: "bp_param", key: k, value: v }));
  const bpUnavailableHtml = renderUnavailableParamsHtml(bpUnavailableEntries);
  $("#node-config-form").innerHTML = `
    <div class="ic-sc-body">
      <div id="node-form-error" class="ic-form-error" hidden role="alert"></div>
      ${bpSuggestionList}
      ${bpIssueBanner}
      ${needsWriteAuth ? `<div class="ic-sc-safety-bar"><span>Internal write actions require authorisation.</span><button type="button" id="bp-card-auth-writes-btn" class="ic-btn-xs">Authorise writes</button></div>` : ""}
      <div class="ic-bp-card-section">
        <div class="ic-bp-card-section-title">Device role mapping</div>
        <div class="ic-sc-token-rows">${rolesHtml || `<div class="ic-muted">No external roles declared.</div>`}</div>
      </div>
      ${exposedParams.length ? `<div class="ic-bp-card-section"><div class="ic-bp-card-section-title">Parameters</div><div class="ic-sc-token-rows">${paramsHtml}</div></div>` : ""}
      ${bpUnavailableHtml}
      <div class="ic-sc-sentence"><div class="ic-sc-row">
        <span class="ic-sc-word">Repeat</span>
        <span class="ic-sc-token-wrap"><input type="number" class="ic-sc-token-input" min="1" max="50" name="bp_reps" value="${reps}" aria-label="Repetitions"></span>
        <span class="ic-sc-word">time(s), wait</span>
        <span class="ic-sc-token-wrap"><input type="number" class="ic-sc-token-input" min="0" step="250" name="bp_delay_ms" value="${delayMs}" aria-label="Delay ms"></span>
        <span class="ic-sc-word">ms between.</span>
      </div></div>
      <div class="ic-bp-actions-row">
        <button type="button" id="bp-card-inspect-btn" class="ic-btn-xs">${bp.expanded ? "Collapse actions" : "Inspect actions"} (${(snap.steps || []).length})</button>
        <button type="button" id="bp-card-unlink-btn" class="ic-btn-xs" title="Convert this block into independent editable actions in this scenario">Unlink copy</button>
        ${updateInfo?.has_update ? `<button type="button" id="bp-card-diff-btn" class="ic-btn-xs">Update v${esc(updateInfo.latest_version)}</button>` : ""}
      </div>
      <details class="ic-sc-details"${opts.expandAdvanced ? " open" : ""}>
        <summary class="ic-sc-details-sum">
          <span class="ic-sc-sum-left">Execution &amp; overrides</span>
          <span class="ic-sc-sum-right" id="sc-ovr-summary-badge">${ovrCount ? `${ovrCount} override(s)` : "Using defaults"}</span>
        </summary>
        <div class="ic-sc-ovr-list">
          <label class="ic-field-inline"><input type="checkbox" name="bp_require_ver"${(activeOverrides.has("require_app_version") ? node.preconditions?.require_app_version !== false : Boolean(scnDef.require_app_version ?? true)) ? " checked" : ""}> Enforce pinned app version</label>
          <div class="ic-sc-token-row"><span class="ic-sc-token-lbl">On failure</span>
            <select name="on_failure" class="ic-sc-token-select">
              <option value="stop"${(pol.on_failure || "stop") === "stop" ? " selected" : ""}>Stop scenario</option>
              <option value="continue"${pol.on_failure === "continue" ? " selected" : ""}>Continue branches</option>
              <option value="skip_dependents"${pol.on_failure === "skip_dependents" ? " selected" : ""}>Skip dependents</option>
            </select>
          </div>
        </div>
      </details>
    </div>
    <div class="ic-sc-actions">
      <span id="sc-foot-status" class="ic-sc-foot-note">${bp.instance_mode === "independent" ? "Unlinked snapshot" : `Pinned v${esc(ver)} · r${rev} · ${(bp.content_hash || "").slice(0, 8)}`}</span>
      <div class="ic-sc-actions-right">
        <button type="button" id="node-cancel-btn" class="ic-btn-xs">Cancel</button>
        <button type="submit" class="ic-pill ic-pill-run">Apply</button>
      </div>
    </div>
  `;

  const form = $("#node-config-form");
  $(`[name="bp_reps"]`, form)?.addEventListener("input", (ev) => {
    if (outPill) outPill.textContent = formatBpRunCount(ev.target.value);
  });
  form.dataset.nodeId = node.id;
  form._resolvedContext = resolved;
  form._activeOverrides = activeOverrides;
  form._bindTokenWrap = (wrap) => {
    syncMagicVarDisplay(wrap, resolved?.variables);
    const inp = $(".ic-sc-token-input", wrap);
    if (inp) {
      inp.addEventListener("input", () => {
        autosizeTokenInput(inp);
        syncMagicVarDisplay(wrap, resolved?.variables);
      });
      inp.addEventListener("blur", () => syncMagicVarDisplay(wrap, resolved?.variables));
    }
    const badge = $(".ic-sc-var-badge", wrap);
    if (badge && inp) {
      badge.addEventListener("click", (ev) => {
        if (ev.target.closest("[data-clear-var]")) return;
        badge.hidden = true;
        inp.hidden = false;
        inp.focus();
      });
    }
  };
  for (const w of $$(".ic-sc-token-wrap", form)) form._bindTokenWrap(w);
  bindUnavailableParamRemoval(form);
  for (const sel of $$(".ic-sc-token-select", form)) {
    sel.addEventListener("change", () => {
      sel.closest(".ic-sc-token-wrap")?.classList.toggle("ic-sc-token-empty", sel.value === "");
    });
  }
  const card = $("#node-card");
  if (card) card.hidden = false;
  state.activeConfigNodeId = node.id;
  positionNodeCard(node.id);
  $(`details.ic-sc-details`, form)?.addEventListener("toggle", () => positionNodeCard(node.id));
  captureNodeCardCleanSnapshot();
  if (opts.focusField) {
    const f = String(opts.focusField);
    const bare = f.replace(/^(bp_param:|param:|bp_role:|role:)/, "");
    const targetInput =
      $(`[name="${CSS.escape(f)}"]`, form) ||
      $(`[name="bp_param:${CSS.escape(bare)}"]`, form) ||
      $(`[name="bp_role:${CSS.escape(bare)}"]`, form);
    if (targetInput) {
      const wrap = targetInput.closest(".ic-sc-token-wrap");
      if (wrap) {
        const b = $(".ic-sc-var-badge", wrap);
        if (b) b.hidden = true;
        targetInput.hidden = false;
      }
      targetInput.focus();
      targetInput.select?.();
    }
  }
}

async function openNodeConfig(nodeId, opts = {}) {
  const node = state.scenario.nodes.find((n) => n.id === nodeId);
  if (!node) return;
  if (!opts._forceSwitch && !$("#node-card")?.hidden && state.activeConfigNodeId && isNodeCardDirty()) {
    if (state.activeConfigNodeId === nodeId) {
      requestCloseNodeCard(null, { restoreFocus: false });
      return;
    }
    requestCloseNodeCard(() => void openNodeConfig(nodeId, { ...opts, _forceSwitch: true }));
    return;
  }
  closePopovers();
  const request = ++state.nodeConfigRequest;
  const card = $("#node-card");
  const hostNote = $("#node-card-host");
  const pendingForm = $("#node-config-form");
  state.activeConfigNodeId = nodeId;
  $("#node-card-title").textContent = node.label;
  $("#node-card-badge").textContent = "";
  hostNote.hidden = true;
  pendingForm.replaceChildren();
  pendingForm.dataset.nodeId = "";
  const loading = document.createElement("div");
  loading.className = "ic-muted";
  loading.setAttribute("role", "status");
  loading.textContent = "Resolving action settings…";
  pendingForm.append(loading);
  card.hidden = false;
  positionNodeCard(nodeId);
  captureNodeCardCleanSnapshot();
  let resolved = null;
  try {
    resolved = await api("scenarios/resolve-node", { scenario: state.scenario, node_id: nodeId });
  } catch { /* the existing local editor remains available */ }
  if (request !== state.nodeConfigRequest || card.hidden) return;
  if (node.kind === "blueprint") {
    if (hostNote) hostNote.hidden = true;
    renderBlueprintNodeConfigCard(node, resolved, opts);
    return;
  }
  const app = state.apps[node.app_id];
  const act = app?.actions.find((a) => a.id === node.action_id);
  const stSpec = state.stateModels?.[node.app_id]?.actions?.[node.action_id];
  $("#node-card-badge").innerHTML = app
    ? `<span class="ic-with-logo">${appLogo(node.app_id, 16)}<span>${esc(inventoryAppName(app))}</span>${act ? originBadge(actionOrigin(app, act)) : ""}</span>`
    : esc(node.kind);
  $("#node-card-title").textContent = node.label;
  if (hostNote) {
    if (app?.platform === "ios") {
      hostNote.hidden = false;
      hostNote.textContent = [app.execution_note, app.device_note].filter(Boolean).join(" ");
    } else {
      hostNote.hidden = true;
      hostNote.textContent = "";
    }
  }
  // Technical return-type badges omitted on normal editing; outputs are exposed cleanly in Variable Picker & Details.
  const outPill = $("#node-card-out-pill");
  if (outPill) outPill.hidden = true;

  const devOpts = `<option value="">Pick phone…</option>` + state.devices.map((d) =>
    `<option value="${esc(d.id)}"${d.id === node.device_id ? " selected" : ""} title="${esc(`${d.alias} · Serial ${d.serial || "—"} (${d.state || "offline"})`)}">${esc(d.alias)}</option>`
  ).join("");
  const tgtOpts = `<option value="">None / Explicit recipient</option>` + state.devices.map((d) =>
    `<option value="${esc(d.id)}"${d.id === node.target_device_id ? " selected" : ""}>${esc(d.alias)}</option>`
  ).join("");

  const suggestions = resolved?.recipient_suggestions || [];
  const contactsDatalist = suggestions.length
    ? `<datalist id="ic-recipient-suggestions">${suggestions.map((s) => `<option value="${esc(s.value)}"></option>`).join("")}</datalist>`
    : "";

  const selDev = state.devices.find((d) => d.id === node.device_id);
  const devTitle = selDev ? `${selDev.alias} · ${selDev.state === "device" ? "online" : "offline"} · Serial: ${selDev.serial || "—"}` : "Select executing phone";
  const phoneDot = `<span class="ic-node-dot ${selDev?.state === "device" ? "ic-dot-ok" : "ic-dot-off"}" title="${esc(devTitle)}"></span>`;
  const phoneTokenHtml = `<span class="ic-sc-phone-pill" data-field-wrap="device_id" title="${esc(devTitle)}">${phoneDot}<select name="device_id" aria-label="Executing phone">${devOpts}</select></span>`;

  const fields = act?.fields || [];
  const fieldMap = Object.fromEntries(fields.map((f) => [f.name, f]));
  const inputMode = (kind) => ({ url: "url", integer: "numeric", number: "decimal" }[kind] || "text");
  const fieldAttributes = (field, name, label) =>
    `name="${esc(name)}" data-value-kind="${esc(field.kind)}" aria-label="${esc(label)}"${field.required ? ' aria-required="true"' : ""}`;

  const renderInlineField = (f) => {
    const pm = f.presentation || {};
    const rawVal = node.inputs[f.name] ?? "";
    const effVal = resolved?.inputs?.[f.name] ?? rawVal;
    const defDisp = pm.default_display ?? "";
    const src = resolved?.sources?.[`in:${f.name}`];
    const isInherited = !rawVal && src && ["app_profile", "device_profile", "persona", "device_default", "scenario_default", "schema_default"].includes(src.source);
    const displayedVal = rawVal !== "" ? rawVal : (isInherited ? effVal : defDisp);
    const listAttr = suggestions.length && RECIPIENT_FIELDS.has(f.name) ? ` list="ic-recipient-suggestions"` : "";
    const ph = pm.placeholder || `Enter ${(pm.display_name || f.label).toLowerCase()}`;
    const provHint = rawVal && defDisp !== "" && rawVal !== defDisp
      ? `Custom value (default: ${defDisp})`
      : (isInherited ? `${src.label}: ${effVal}. Edit to override.` : (defDisp !== "" ? `Default: ${defDisp}` : ""));
    const fullTip = [pm.help, provHint].filter(Boolean).join(" · ");
    const attrs = fieldAttributes(f, `in:${f.name}`, pm.display_name || f.label);

    if (f.kind === "boolean") {
      return `<span class="ic-sc-token-wrap" data-field-wrap="in:${esc(f.name)}" data-default-val="${esc(defDisp)}" title="${esc(fullTip)}"><select class="ic-sc-token-select" ${attrs}>` +
        `<option value="">${defDisp !== "" ? esc(defDisp) : (isInherited ? esc(effVal) : "Select…")}</option>` +
        `<option value="true"${rawVal === "true" ? " selected" : ""}>true</option>` +
        `<option value="false"${rawVal === "false" ? " selected" : ""}>false</option></select></span>`;
    }
    const choices = (Array.isArray(f.choices) && f.choices.length ? f.choices : (Array.isArray(pm.choices) ? pm.choices : []));
    if (f.kind === "choice" || choices.length > 0) {
      const cleanDef = String(f.default ?? "").replace(/^['"]|['"]$/g, "");
      const defChoice = choices.find((c) => String(c.value) === cleanDef || String(c.value) === String(effVal) || String(c.label) === defDisp);
      const unsetLabel = defChoice
        ? `${defChoice.label} (default)`
        : (defDisp !== "" ? defDisp : (isInherited ? effVal : "Select…"));
      const hasCustomRaw = rawVal !== "" && !choices.some((c) => String(c.value) === String(rawVal));
      const optsHtml = `<option value="">${esc(unsetLabel)}</option>` +
        choices.map((c) => `<option value="${esc(c.value)}"${String(rawVal) === String(c.value) ? " selected" : ""}>${esc(c.label)}</option>`).join("") +
        (hasCustomRaw ? `<option value="${esc(rawVal)}" selected>${esc(rawVal)}</option>` : "");
      return `<span class="ic-sc-token-wrap${rawVal ? "" : " ic-sc-token-empty"}" data-field-wrap="in:${esc(f.name)}" data-field-kind="${esc(f.kind)}" data-default-val="${esc(defChoice?.value ?? defDisp)}" title="${esc(fullTip)}"><select class="ic-sc-token-select" ${attrs}>${optsHtml}</select></span>`;
    }
    const pickerSpec = pm.picker;
    const hasPicker = Boolean(pickerSpec && window.PumaPickers?.has(pickerSpec.type));
    const pickerSvg = `<svg width="12" height="12" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true"><path d="M8 14.5s4.5-4.3 4.5-8A4.5 4.5 0 1 0 3.5 6.5c0 3.7 4.5 8 4.5 8Z"/><circle cx="8" cy="6.5" r="1.5"/></svg>`;
    const pickerBtnHtml = hasPicker
      ? `<button type="button" class="ic-sc-picker-btn" data-open-picker="in:${esc(f.name)}" data-picker-type="${esc(pickerSpec.type)}" title="${esc(pickerSpec.label || "Open picker")}" aria-label="${esc(pickerSpec.label || "Open picker")}">${pickerSvg}</button>`
      : "";
    const srcOrigin = describeFieldSource(f.name, displayedVal, resolved, Boolean(f.required));
    const srcChipHtml = `<button type="button" class="ic-src-chip ${srcOrigin.cls}" data-open-var="in:${esc(f.name)}" data-var-kind="${esc(f.kind)}" title="${esc(srcOrigin.title)} — click to choose value source">` +
      `<span aria-hidden="true">${srcOrigin.icon}</span><span>${esc(srcOrigin.label)}</span></button>`;
    const isSecretInp = /(password|passcode|secret|token|pin|cookie)/i.test(f.name) && !/^\{\{[^}]+\}\}$/.test(String(displayedVal || ""));
    const inp = f.kind === "multiline" || f.kind === "json"
      ? `<textarea class="ic-sc-token-input ic-sc-token-area" ${attrs} rows="1" placeholder="${esc(ph)}">${esc(displayedVal)}</textarea>`
      : `<input type="${isSecretInp ? "password" : "text"}" class="ic-sc-token-input" inputmode="${inputMode(f.kind)}" ${attrs} value="${esc(displayedVal)}" placeholder="${esc(ph)}"${listAttr}>`;
    return `<span class="ic-sc-token-wrap${displayedVal ? "" : " ic-sc-token-empty"}" data-field-wrap="in:${esc(f.name)}" data-field-kind="${esc(f.kind)}" data-field-req="${f.required ? "1" : "0"}" data-default-val="${esc(defDisp)}" data-inherited-val="${isInherited ? esc(String(effVal)) : ""}" title="${esc(fullTip)}">` +
      `${inp}` +
      `<span class="ic-sc-var-badge" hidden><span class="ic-sc-var-kind-tag"></span><span class="ic-sc-var-text"></span><button type="button" class="ic-sc-var-clear" data-clear-var="in:${esc(f.name)}" title="Remove variable" aria-label="Remove variable">×</button></span>` +
      `${pickerBtnHtml}` +
      `${srcChipHtml}` +
      `<button type="button" class="ic-sc-var-btn" data-open-var="in:${esc(f.name)}" data-var-kind="${esc(f.kind)}" title="Choose value source or Magic Variable" aria-label="Insert variable">{x}</button>` +
      `</span>`;
  };

  const sentSpec = act?.presentation?.sentence || act?.sentence;
  let primaryHtml = "";
  const shownFieldNames = new Set();
  const renderRowHtml = (row, rowIdx = 0) => {
    const chunks = [];
    for (let i = 0; i < row.length; i++) {
      const seg = row[i];
      const next = row[i + 1];
      const nextText = next && next.kind === "text" ? String(next.text || "") : "";
      const nextLeadMatch = nextText.match(/^\s*([.,?!:;])(?:\s+(.*))?$/);
      const isNextPunct = Boolean(nextLeadMatch);
      let segHtml = "";
      if (seg.kind === "text") {
        let txt = String(seg.text || "");
        if (rowIdx > 0 && chunks.length === 0) txt = txt.replace(/^[.,;:]\s*/, "");
        if (txt.trim()) segHtml = `<span class="ic-sc-word">${esc(txt)}</span>`;
      } else if (seg.kind === "phone") {
        segHtml = phoneTokenHtml;
      } else if (seg.kind === "field" && fieldMap[seg.name] && !shownFieldNames.has(seg.name)) {
        shownFieldNames.add(seg.name);
        segHtml = renderInlineField(fieldMap[seg.name]) + (seg.unit ? `<span class="ic-sc-word">${esc(seg.unit)}</span>` : "");
      }
      if (!segHtml) continue;
      if (isNextPunct && nextLeadMatch) {
        chunks.push(`<span class="ic-sc-tail">${segHtml}<span class="ic-sc-punct">${esc(nextLeadMatch[1])}</span></span>`);
        const rem = String(nextLeadMatch[2] || "").trim();
        if (rem) chunks.push(`<span class="ic-sc-word">${esc(rem)}</span>`);
        i++;
      } else {
        chunks.push(segHtml);
      }
    }
    return `<div class="ic-sc-row">${chunks.join("")}</div>`;
  };

  if (node.kind === "loop") {
    primaryHtml = `<div class="ic-sc-sentence"><div class="ic-sc-row"><span class="ic-sc-word">Repeat</span>` +
      `<span class="ic-sc-token-wrap" data-field-wrap="ctrl:count"><input type="number" class="ic-sc-token-input" min="1" max="50" name="ctrl:count" value="${Number(node.control?.count || 2)}"></span>` +
      `<span class="ic-sc-word">times.</span></div></div>`;
  } else if (node.kind === "condition") {
    primaryHtml = `<div class="ic-sc-sentence"><div class="ic-sc-row"><span class="ic-sc-word">Continue when</span>` +
      `<span class="ic-sc-token-wrap" data-field-wrap="ctrl:expression"><input type="text" class="ic-sc-token-input" name="ctrl:expression" value="${esc(node.control?.expression || "on_success")}"></span>.</div></div>`;
  } else {
    const rows = sentSpec?.rows?.length ? sentSpec.rows : sentSpec?.segments?.length ? [sentSpec.segments]
      : [[{ kind: "text", text: `${node.label} on` }, { kind: "phone" }, { kind: "text", text: "." }]];
    primaryHtml = `<div class="ic-sc-sentence">` + rows.map(renderRowHtml).join("") + `</div>`;
    const extraPrimaryNames = [...new Set([
      ...(sentSpec?.extra_primary || []),
      ...fields.filter((f) => f.required || (f.presentation?.placement || "primary") === "primary").map((f) => f.name),
    ])].filter((fn) => fieldMap[fn] && !shownFieldNames.has(fn));
    const ungroupedNames = extraPrimaryNames.filter((fn) => fieldMap[fn].presentation?.group !== "route_matching");
    const routeMatchNames = extraPrimaryNames.filter((fn) => fieldMap[fn]?.presentation?.group === "route_matching");
    const renderExtraRow = (fn) => {
      const f = fieldMap[fn];
      if (!f) return "";
      shownFieldNames.add(fn);
      const pm = f.presentation || {};
      return `<div class="ic-sc-token-row" data-primary-row="in:${esc(fn)}">` +
        `<span class="ic-sc-token-lbl" title="${esc(pm.help || "")}">${esc(pm.display_name || f.label)}</span>` +
        `${renderInlineField(f)}` +
        (pm.unit ? `<span class="ic-sc-word">${esc(pm.unit)}</span>` : "") +
        `</div>`;
    };
    if (ungroupedNames.length) {
      primaryHtml += `<div class="ic-sc-token-rows">` + ungroupedNames.map(renderExtraRow).join("") + `</div>`;
    }
    if (routeMatchNames.length) {
      const missingMatchCount = routeMatchNames.filter((fn) => !String(node.inputs?.[fn] ?? "").trim()).length;
      primaryHtml += `<details class="ic-sc-subgrp" data-field-group="route_matching" open>` +
        `<summary class="ic-sc-subgrp-sum">` +
        `<span>Android UI matching (required)</span>` +
        `<span id="sc-subgrp-badge" class="ic-subgrp-badge ${missingMatchCount ? "ic-subgrp-warn" : "ic-subgrp-ok"}">${missingMatchCount ? `${missingMatchCount} missing` : "Matched"}</span>` +
        `</summary>` +
        `<div class="ic-sc-subgrp-hint">` +
        `<span>Exact autocomplete &amp; header strings verified by Google Maps.</span>` +
        `<button type="button" id="sc-match-endpoints-btn" class="ic-btn-xs">Match endpoints</button>` +
        `</div>` +
        `<div class="ic-sc-token-rows">` + routeMatchNames.map(renderExtraRow).join("") + `</div>` +
        `</details>`;
    }
  }

  const remainingFields = fields.filter((f) => !shownFieldNames.has(f.name));
  const allSessFields = (app?.session_fields || []).filter(
    (field) => !resolved?.session_inputs || Object.hasOwn(resolved.session_inputs, field.name)
  );
  const missingReqSessFields = allSessFields.filter((f) =>
    f.required && f.name !== "writes_authorized" &&
    !String(resolved?.session_inputs?.[f.name] ?? node.session_inputs?.[f.name] ?? "").trim()
  );
  const missingReqSessNames = new Set(missingReqSessFields.map((f) => f.name));
  const renderSessCtrl = (f) => {
    const rawVal = node.session_inputs?.[f.name] ?? "";
    const effVal = resolved?.session_inputs?.[f.name] ?? rawVal;
    const src = resolved?.sources?.[`session:${f.name}`];
    const isInherited = !rawVal && effVal !== "";
    const shown = rawVal !== "" ? rawVal : (isInherited ? effVal : "");
    const badge = isInherited
      ? `<span class="ic-inherit-badge">${esc(src?.label || "Inherited")}</span>`
      : "";
    const listAttr = suggestions.length && RECIPIENT_FIELDS.has(f.name) ? ` list="ic-recipient-suggestions"` : "";
    const attrs = fieldAttributes(f, `sess:${f.name}`, f.label);
    const inheritedAttr = `data-inherited-val="${isInherited ? esc(String(effVal)) : ""}"`;
    const placeholder = esc(isInherited ? "Edit to override" : `Enter ${f.label.toLowerCase()}`);
    const ctrl = f.kind === "boolean"
      ? `<select class="ic-sc-token-select" ${attrs}><option value="">${isInherited ? `Inherited (${esc(effVal)})` : "Select…"}</option>` +
        `<option value="false"${rawVal === "false" ? " selected" : ""}>false</option><option value="true"${rawVal === "true" ? " selected" : ""}>true</option></select>`
      : f.kind === "json" || f.kind === "multiline"
        ? `<textarea class="ic-sc-token-input ic-sc-token-area" ${attrs} ${inheritedAttr} rows="1" placeholder="${placeholder}">${esc(shown)}</textarea>`
        : `<input type="text" class="ic-sc-token-input" inputmode="${inputMode(f.kind)}" ${attrs} ${inheritedAttr} value="${esc(shown)}"${listAttr} placeholder="${placeholder}">`;
    return { badge, ctrl, isInherited };
  };
  const requiredSessHtml = missingReqSessFields.map((f) => {
    const { badge, ctrl } = renderSessCtrl(f);
    return `<div class="ic-field" data-field-wrap="sess:${esc(f.name)}"><label>${esc(f.label)} * ${badge}</label>${ctrl}</div>`;
  }).join("");
  const configuredSessFields = allSessFields
    .filter((f) =>
      !missingReqSessNames.has(f.name) &&
      ((f.required && f.name !== "writes_authorized") || (IDENTITY_SESSION_FIELDS.includes(f.name) && !fieldMap[f.name]))
    )
    .filter((f) => String(resolved?.session_inputs?.[f.name] || node.session_inputs?.[f.name] || "").trim());
  const identitySessHtml = configuredSessFields
    .map((f) => {
      const { badge, ctrl } = renderSessCtrl(f);
      return `<div class="ic-sc-token-row" data-field-wrap="sess:${esc(f.name)}"><span class="ic-sc-token-lbl">${esc(f.label)}</span><span class="ic-sc-token-wrap">${ctrl}</span>${badge}</div>`;
    }).join("");

  const needsWriteAuth = allSessFields.some((f) => f.name === "writes_authorized") &&
    String(resolved?.session_inputs?.writes_authorized || "").toLowerCase() !== "true";

  const scnDef = state.scenario.defaults || {};
  const pol = resolved?.policies || {};
  const checks = [["manual", "Operator review"], ["true", "Returns true"], ["false", "Returns false"], ["contains", "Contains text"], ["equals", "Equals text"]];

  // Determine exception-based active overrides cleanly (preserves backwards compatibility with existing saved scenarios)
  const activeOverrides = new Set(node.overrides || []);
  if ((Number(node.repeat?.count || 1) > 1) || (Number(node.repeat?.delay_ms || 0) > 0)) {
    activeOverrides.add("repeat");
  }
  if (node.assertions && (node.assertions.check !== "manual" || node.assertions.target || node.assertions.expected)) {
    activeOverrides.add("assertions");
  }
  if (node.ground_truth?.tag) activeOverrides.add("gt_tag");
  if (node.target_device_id) activeOverrides.add("target_device_id");
  if (node.advanced?.notes) activeOverrides.add("notes");
  const identityShown = new Set(configuredSessFields.map((f) => f.name));
  const shownSessNames = new Set([...missingReqSessNames, ...identityShown]);
  for (const k of Object.keys(node.session_inputs || {})) {
    if (!shownSessNames.has(k) && String(node.session_inputs[k] ?? "") !== "") {
      activeOverrides.add(`sess:${k}`);
    }
  }
  for (const f of remainingFields) {
    if (String(node.inputs?.[f.name] ?? "") !== "") {
      activeOverrides.add(`in:${f.name}`);
    }
  }

  const buildOverrideCatalog = () => {
    const defMs = Number(scnDef.delay_before_ms ?? 0);
    const defTo = Number(scnDef.timeout_s ?? 120);
    const defAtt = Number(scnDef.max_attempts ?? 1);
    const defBack = Number(scnDef.backoff_ms ?? 500);
    const defFail = String(scnDef.on_failure || "stop");
    const defShot = Boolean(scnDef.capture_screenshot ?? true);
    const defGtl = Boolean(scnDef.record_gtl ?? true);
    const defVer = Boolean(scnDef.require_app_version ?? true);
    const failLabels = { stop: "Stop scenario", continue: "Continue other branches", skip_dependents: "Skip dependents" };
    const items = [
      { key: "delay_before_ms", group: "Timing & execution", label: "Wait before starting", inherited: `${(defMs / 1000)}s` },
      { key: "timeout_s", group: "Timing & execution", label: "Timeout", inherited: `${defTo}s` },
      { key: "max_attempts", group: "Timing & execution", label: "Retry count", inherited: `${defAtt} attempt${defAtt === 1 ? "" : "s"}` },
      { key: "backoff_ms", group: "Timing & execution", label: "Retry delay", inherited: `${defBack}ms` },
      { key: "repeat", group: "Timing & execution", label: "Repeat action", inherited: "1 time" },
      { key: "on_failure", group: "Timing & execution", label: "Failure behaviour", inherited: failLabels[defFail] || defFail },
      { key: "assertions", group: "Evidence & verification", label: "Outcome check", inherited: "Operator review" },
      { key: "capture_screenshot", group: "Evidence & verification", label: "Capture screenshot", inherited: defShot ? "Yes" : "No" },
      { key: "record_gtl", group: "Evidence & verification", label: "Record GTL log", inherited: defGtl ? "Yes" : "No" },
      { key: "gt_tag", group: "Evidence & verification", label: "Evidence tag", inherited: "None" },
      { key: "require_app_version", group: "Safety & version", label: "Enforce pinned app version", inherited: defVer ? "Yes" : "No" },
      ...(act?.requires_recipient || node.target_device_id ? [{ key: "target_device_id", group: "Context & profile", label: "Target phone profile", inherited: "Explicit / profile" }] : []),
      ...remainingFields.map((f) => ({
        key: `in:${f.name}`,
        group: "Action parameters",
        label: f.presentation?.display_name || f.label,
        inherited: f.presentation?.default_display || "Unset",
      })),
      ...allSessFields.filter((f) => !missingReqSessNames.has(f.name)).map((f) => ({
        key: `sess:${f.name}`,
        group: "Account & session",
        label: f.label,
        inherited: resolved?.session_inputs?.[f.name] || "Unset",
      })),
      { key: "notes", group: "Execution notes", label: "Selector override / notes", inherited: "None" },
    ];
    return items;
  };
  const overrideCatalog = buildOverrideCatalog();

  const renderOverrideRow = (key) => {
    const removeBtn = `<button type="button" class="ic-sc-ovr-remove" data-remove-override="${esc(key)}" title="Remove override and restore inherited default" aria-label="Remove override">×</button>`;
    if (key === "delay_before_ms") {
      const curMs = activeOverrides.has("delay_before_ms") ? (node.timing?.delay_before_ms ?? pol.delay_before_ms ?? 0) : (scnDef.delay_before_ms ?? 0);
      const curSec = Math.round((Number(curMs) / 1000) * 100) / 100;
      return `<div class="ic-sc-ovr-row" data-ovr-row="delay_before_ms"><div class="ic-sc-ovr-content"><div class="ic-sc-ovr-sent">` +
        `<span>Wait</span><span class="ic-sc-token-wrap"><input type="text" class="ic-sc-token-input" inputmode="decimal" name="ovr:delay_before_s" value="${esc(String(curSec))}" aria-label="Wait seconds before starting"></span><span>seconds before starting.</span>` +
        `</div></div>${removeBtn}</div>`;
    }
    if (key === "timeout_s") {
      const curTo = activeOverrides.has("timeout_s") ? (node.timing?.timeout_s ?? pol.timeout_s ?? 120) : (scnDef.timeout_s ?? 120);
      return `<div class="ic-sc-ovr-row" data-ovr-row="timeout_s"><div class="ic-sc-ovr-content"><div class="ic-sc-ovr-sent">` +
        `<span>Allow up to</span><span class="ic-sc-token-wrap"><input type="text" class="ic-sc-token-input" inputmode="numeric" name="timeout_s" value="${esc(String(curTo))}" aria-label="Timeout seconds"></span><span>seconds.</span>` +
        `</div></div>${removeBtn}</div>`;
    }
    if (key === "max_attempts") {
      const curAtt = activeOverrides.has("max_attempts") ? (node.retry?.max_attempts ?? pol.max_attempts ?? 1) : (scnDef.max_attempts ?? 1);
      return `<div class="ic-sc-ovr-row" data-ovr-row="max_attempts"><div class="ic-sc-ovr-content"><div class="ic-sc-ovr-sent">` +
        `<span>Retry</span><span class="ic-sc-token-wrap"><input type="text" class="ic-sc-token-input" inputmode="numeric" name="max_attempts" value="${esc(String(curAtt))}" aria-label="Max retries"></span><span>time${Number(curAtt) === 1 ? "" : "s"} if unsuccessful.</span>` +
        `</div></div>${removeBtn}</div>`;
    }
    if (key === "backoff_ms") {
      const curBack = activeOverrides.has("backoff_ms") ? (node.retry?.backoff_ms ?? pol.backoff_ms ?? 500) : (scnDef.backoff_ms ?? 500);
      return `<div class="ic-sc-ovr-row" data-ovr-row="backoff_ms"><div class="ic-sc-ovr-content"><div class="ic-sc-ovr-sent">` +
        `<span>Wait</span><span class="ic-sc-token-wrap"><input type="text" class="ic-sc-token-input" inputmode="numeric" name="backoff_ms" value="${esc(String(curBack))}" aria-label="Retry backoff ms"></span><span>ms between retries.</span>` +
        `</div></div>${removeBtn}</div>`;
    }
    if (key === "repeat") {
      const curCount = activeOverrides.has("repeat") ? Math.max(1, Math.min(50, Number(node.repeat?.count ?? 1))) : 1;
      const curDelay = activeOverrides.has("repeat") ? Math.max(0, Number(node.repeat?.delay_ms ?? 0)) : 0;
      return `<div class="ic-sc-ovr-row" data-ovr-row="repeat"><div class="ic-sc-ovr-content"><div class="ic-sc-ovr-sent">` +
        `<span>Repeat</span>` +
        `<span class="ic-sc-token-wrap" data-field-wrap="repeat_count"><input type="number" class="ic-sc-token-input" min="1" max="50" inputmode="numeric" name="repeat_count" value="${esc(String(curCount))}" aria-label="Repetition count"></span>` +
        `<span>time(s), wait</span>` +
        `<span class="ic-sc-token-wrap" data-field-wrap="repeat_delay_ms"><input type="number" class="ic-sc-token-input" min="0" step="250" inputmode="numeric" name="repeat_delay_ms" value="${esc(String(curDelay))}" aria-label="Delay between repetitions (ms)"></span>` +
        `<span>ms between repetitions.</span>` +
        `</div><div class="ic-muted">Intentional repetitions (1–50). Distinct from failure retries (<code>max_attempts</code>), which only re-run pre-activity errors.</div>` +
        `</div>${removeBtn}</div>`;
    }
    if (key === "on_failure") {
      const curFail = activeOverrides.has("on_failure") ? (node.on_failure || pol.on_failure || "stop") : (scnDef.on_failure || "stop");
      return `<div class="ic-sc-ovr-row" data-ovr-row="on_failure"><div class="ic-sc-ovr-content"><div class="ic-sc-ovr-sent">` +
        `<span>On failure,</span><span class="ic-sc-phone-pill"><select name="on_failure" aria-label="On failure">` +
        `<option value="stop"${curFail === "stop" ? " selected" : ""}>Stop scenario</option>` +
        `<option value="continue"${curFail === "continue" ? " selected" : ""}>Continue other branches</option>` +
        `<option value="skip_dependents"${curFail === "skip_dependents" ? " selected" : ""}>Skip dependents</option>` +
        `</select></span><span>.</span>` +
        `</div></div>${removeBtn}</div>`;
    }
    if (key === "assertions") {
      const curChk = node.assertions?.check || "manual";
      const curTgt = node.assertions?.target || "";
      const curExp = node.assertions?.expected || "";
      return `<div class="ic-sc-ovr-row" data-ovr-row="assertions"><div class="ic-sc-ovr-content"><div class="ic-sc-ovr-sent">` +
        `<span>Verify using</span><span class="ic-sc-phone-pill"><select name="check" aria-label="Outcome check">${checks.map(([k, l]) => `<option value="${k}"${curChk === k ? " selected" : ""}>${esc(l)}</option>`).join("")}</select></span><span>.</span>` +
        `</div>` +
        `<div class="ic-sc-ovr-subrow" id="sc-assert-target-wrap" data-field-wrap="target"${["contains", "equals"].includes(curChk) ? "" : " hidden"}><span id="sc-assert-target-lbl">${curChk === "equals" ? "Require equals" : "Require contains"}</span>` +
        `<span class="ic-sc-token-wrap"><input type="text" class="ic-sc-token-input" name="target" value="${esc(curTgt)}" placeholder="Enter expected text"></span></div>` +
        `<div class="ic-sc-ovr-subrow" id="sc-assert-expected-wrap"><span>Note:</span>` +
        `<span class="ic-sc-token-wrap"><input type="text" class="ic-sc-token-input" name="expected" value="${esc(curExp)}" placeholder="Describe expected evidence (optional)"></span></div>` +
        `<div id="sc-check-note" class="ic-muted"></div>` +
        `</div>${removeBtn}</div>`;
    }
    if (key === "capture_screenshot") {
      const curShot = activeOverrides.has("capture_screenshot") ? Boolean(node.ground_truth?.capture_screenshot) : Boolean(scnDef.capture_screenshot ?? true);
      return `<div class="ic-sc-ovr-row" data-ovr-row="capture_screenshot"><div class="ic-sc-ovr-content"><label class="ic-field-inline"><input type="checkbox" name="capture_screenshot"${curShot ? " checked" : ""}> Capture screenshot after action</label></div>${removeBtn}</div>`;
    }
    if (key === "record_gtl") {
      const curGtl = activeOverrides.has("record_gtl") ? Boolean(node.ground_truth?.record_gtl) : Boolean(scnDef.record_gtl ?? true);
      return `<div class="ic-sc-ovr-row" data-ovr-row="record_gtl"><div class="ic-sc-ovr-content"><label class="ic-field-inline"><input type="checkbox" name="record_gtl"${curGtl ? " checked" : ""}> Record ground-truth log (GTL)</label></div>${removeBtn}</div>`;
    }
    if (key === "gt_tag") {
      return `<div class="ic-sc-ovr-row" data-ovr-row="gt_tag"><div class="ic-sc-ovr-content"><div class="ic-sc-ovr-sent"><span>Tag evidence as</span>` +
        `<span class="ic-sc-token-wrap"><input type="text" class="ic-sc-token-input" name="gt_tag" value="${esc(node.ground_truth?.tag || "")}" placeholder="Enter evidence tag"></span><span>.</span>` +
        `</div></div>${removeBtn}</div>`;
    }
    if (key === "require_app_version") {
      const curVer = activeOverrides.has("require_app_version") ? (node.preconditions?.require_app_version !== false) : Boolean(scnDef.require_app_version ?? true);
      return `<div class="ic-sc-ovr-row" data-ovr-row="require_app_version"><div class="ic-sc-ovr-content"><label class="ic-field-inline"><input type="checkbox" name="require_app_version"${curVer ? " checked" : ""}> Enforce pinned app version</label></div>${removeBtn}</div>`;
    }
    if (key === "target_device_id") {
      return `<div class="ic-sc-ovr-row" data-ovr-row="target_device_id"><div class="ic-sc-ovr-content"><div class="ic-sc-ovr-sent"><span>Recipient profile from</span>` +
        `<span class="ic-sc-phone-pill"><select name="target_device_id" aria-label="Target phone">${tgtOpts}</select></span><span>.</span>` +
        `</div></div>${removeBtn}</div>`;
    }
    if (key === "notes") {
      return `<div class="ic-sc-ovr-row" data-ovr-row="notes"><div class="ic-sc-ovr-content"><div class="ic-field"><label>Selector override / execution notes</label><textarea name="notes" rows="2" placeholder="Enter selector notes or execution override">${esc(node.advanced?.notes || "")}</textarea></div></div>${removeBtn}</div>`;
    }
    if (key.startsWith("in:")) {
      const fn = key.slice(3);
      const f = fieldMap[fn];
      if (!f) return "";
      const pm = f.presentation || {};
      return `<div class="ic-sc-ovr-row" data-ovr-row="${esc(key)}"><div class="ic-sc-ovr-content"><div class="ic-sc-ovr-sent">` +
        `<span>${esc(pm.display_name || f.label)}:</span>${renderInlineField(f)}${pm.unit ? `<span>${esc(pm.unit)}</span>` : ""}<span>.</span>` +
        `</div></div>${removeBtn}</div>`;
    }
    if (key.startsWith("sess:")) {
      const sn = key.slice(5);
      const sf = allSessFields.find((item) => item.name === sn);
      if (!sf) return "";
      const { ctrl } = renderSessCtrl(sf);
      return `<div class="ic-sc-ovr-row" data-ovr-row="${esc(key)}"><div class="ic-sc-ovr-content"><div class="ic-sc-ovr-sent">` +
        `<span>${esc(sf.label)}:</span><span class="ic-sc-token-wrap">${ctrl}</span>` +
        `</div></div>${removeBtn}</div>`;
    }
    return "";
  };

  const inheritedNotes = [];
  if (resolved?.profile?.account_login) {
    inheritedNotes.push(`<span class="ic-inherit-badge">Account</span> ${esc(resolved.profile.account_login)}`);
  }
  if (suggestions.some((s) => s.kind !== "approved_contact")) {
    inheritedNotes.push(`<span class="ic-inherit-badge">Recipients</span> other phones`);
  }

  const ovrCount = activeOverrides.size;
  const openAdvanced = Boolean(opts.expandAdvanced || (opts.focusField && activeOverrides.has(opts.focusField)));
  const activeOvrHtml = Array.from(activeOverrides).map(renderOverrideRow).filter(Boolean).join("");

  const buildAccountStripHtml = (resCtx) => {
    const ac = resCtx?.account_context;
    if (!ac) return "";
    const showStrip = Boolean(
      app?.requires_account || act?.requires_recipient ||
      ac.account_identifier || ac.account_display || ac.persona_name ||
      fields.some((f) => RECIPIENT_FIELDS.has(f.name))
    );
    if (!showStrip) return "";
    const acctText = ac.account_display && ac.account_identifier && ac.account_display !== ac.account_identifier
      ? `${ac.account_display} (${ac.account_identifier})`
      : (ac.account_display || ac.account_identifier || "No account configured");
    const statusPill = ac.is_login_confirmed
      ? `<span class="ic-dev-badge ic-dev-badge-online">Login confirmed</span>`
      : (ac.account_identifier || ac.account_display)
        ? `<span class="ic-dev-badge ic-dev-badge-warn">Login unconfirmed</span>`
        : `<span class="ic-dev-badge ic-dev-badge-offline">No account</span>`;
    return `<div class="ic-sc-acct-strip" id="sc-acct-strip">` +
      `<div class="ic-sc-acct-row">` +
        `<span>From</span>` +
        (ac.persona_name ? `<span class="ic-dev-badge ic-dev-badge-persona">Persona: ${esc(ac.persona_name)}</span>` : "") +
        `<span class="ic-dev-badge ic-dev-badge-ok">${esc(acctText)}</span>` +
        statusPill +
        `<span>on <strong>${esc(ac.device_alias || "selected device")}</strong></span>` +
        (node.device_id ? `<button type="button" class="ic-sc-link-btn" data-open-dev-modal="${esc(node.device_id)}">Profile</button>` : "") +
      `</div>` +
      `<div class="ic-muted">Account and recipient suggestions inherited from ${esc(ac.device_alias || "device")} profile. ${esc(ac.non_auth_notice || "")}</div>` +
    `</div>`;
  };

  const buildRecipWarningHtml = (resCtx) => {
    const rw = resCtx?.recipient_warning;
    if (!rw) return "";
    const sug = (resCtx?.recipient_suggestions || [])[0];
    const inh = resCtx?.available_sources?.[rw.field]?.inherited;
    return `<div class="ic-sc-recip-warn" id="sc-recipient-warning" role="status">` +
      `<div><strong>Manual recipient check:</strong> ${esc(rw.message)}</div>` +
      `<div class="ic-sc-recip-warn-actions">` +
        `<button type="button" class="ic-btn-xs" data-rw-keep="1">Keep manual value</button>` +
        (sug ? `<button type="button" class="ic-btn-xs ic-btn-primary-xs" data-rw-use="${esc(rw.field)}" data-rw-val="${esc(sug.value)}">Use suggestion (${esc(sug.value)})</button>` : "") +
        (inh?.available && inh.preview ? `<button type="button" class="ic-btn-xs" data-rw-use="${esc(rw.field)}" data-rw-val="${esc(inh.preview)}">Restore inherited (${esc(inh.preview)})</button>` : "") +
      `</div>` +
    `</div>`;
  };

  const knownSessNameSet = new Set(allSessFields.map((f) => f.name));
  const actionUnavailableEntries = [
    ...Object.entries(node.inputs || {})
      .filter(([k, v]) => !Object.prototype.hasOwnProperty.call(fieldMap, k) && v !== undefined)
      .map(([k, v]) => ({ bucket: "in", key: k, value: v })),
    ...Object.entries(node.session_inputs || {})
      .filter(([k, v]) => !knownSessNameSet.has(k) && v !== undefined)
      .map(([k, v]) => ({ bucket: "sess", key: k, value: v })),
  ];
  const actionUnavailableHtml = renderUnavailableParamsHtml(actionUnavailableEntries);

  $("#node-config-form").innerHTML = `
    <div class="ic-sc-body">
      <div id="node-form-error" class="ic-form-error" hidden role="alert"></div>
      <div id="sc-acct-strip-wrap">${buildAccountStripHtml(resolved)}</div>
      <div id="sc-recip-warn-wrap">${buildRecipWarningHtml(resolved)}</div>
      ${contactsDatalist}
      ${needsWriteAuth ? `<div class="ic-sc-safety-bar" id="sc-write-auth-bar"><span>Writes to test recipients require authorisation.</span><button type="button" id="sc-auth-writes-btn" class="ic-btn-xs">Authorise writes</button></div><input type="hidden" id="sc-write-auth-hidden" name="sess:writes_authorized" value="">` : ""}
      ${primaryHtml}
      ${identitySessHtml ? `<div class="ic-sc-token-rows">${identitySessHtml}</div>` : ""}
      ${requiredSessHtml ? `<div class="ic-sc-req-sess">${requiredSessHtml}</div>` : ""}
      ${inheritedNotes.length ? `<div class="ic-sc-inherit-note">${inheritedNotes.join(" · ")} <span class="ic-muted">Edit a value to override it. Type any recipient; suggestions are optional.</span></div>` : ""}
      ${actionUnavailableHtml}

      <details class="ic-sc-details"${openAdvanced ? " open" : ""}>
        <summary class="ic-sc-details-sum">
          <span class="ic-sc-sum-left">Execution &amp; overrides</span>
          <span class="ic-sc-sum-right" id="sc-ovr-summary-badge">${ovrCount ? `<span class="ic-inherit-badge ic-override-badge">${ovrCount} override${ovrCount > 1 ? "s" : ""}</span>` : "Using defaults"}</span>
        </summary>
        <div class="ic-sc-ovr-intro">
          <span>All other settings are inherited from scenario &amp; profiles.</span>
          <button type="button" id="sc-view-inherited-btn" class="ic-sc-link-btn">View inherited</button>
        </div>
        <div id="sc-ovr-list" class="ic-sc-ovr-list">${activeOvrHtml}</div>
        <div class="ic-sc-ovr-controls">
          <button type="button" id="sc-add-ovr-btn" class="ic-sc-add-ovr-btn">+ Add override</button>
        </div>
      </details>
    </div>

    <div class="ic-sc-actions">
      <span id="sc-foot-status" class="ic-sc-foot-note" title="Click to inspect inherited settings">${ovrCount ? `${ovrCount} override${ovrCount > 1 ? "s" : ""} active` : "Scenario defaults inherited"}</span>
      <div class="ic-sc-actions-right">
        <button type="button" id="node-cancel-btn" class="ic-btn-xs">Cancel</button>
        <button type="submit" class="ic-pill ic-pill-run">Apply</button>
      </div>
    </div>
  `;

  const form = $("#node-config-form");
  form.dataset.nodeId = nodeId;
  form._resolvedContext = resolved;
  form._activeOverrides = activeOverrides;
  form._overrideCatalog = overrideCatalog;
  form._renderOverrideRow = renderOverrideRow;
  const syncAllSourceChips = () => {
    for (const wrap of $$(".ic-sc-token-wrap[data-field-wrap^='in:']", form)) {
      const fkey = wrap.dataset.fieldWrap || "";
      const bare = fkey.slice(3);
      const inp = $(`[name="${CSS.escape(fkey)}"]`, wrap);
      const chip = $(`.ic-src-chip`, wrap);
      if (!inp || !chip) continue;
      const isReq = wrap.dataset.fieldReq === "1";
      const srcOrigin = describeFieldSource(bare, inp.value, form._resolvedContext, isReq);
      const nextKey = `${srcOrigin.cls}|${srcOrigin.icon}|${srcOrigin.label}`;
      if (chip.dataset.srcKey === nextKey) continue;
      chip.dataset.srcKey = nextKey;
      chip.className = `ic-src-chip ${srcOrigin.cls}`;
      chip.title = `${srcOrigin.title} — click to choose value source`;
      const spans = chip.querySelectorAll("span");
      if (spans.length === 2) {
        spans[0].textContent = srcOrigin.icon;
        spans[1].textContent = srcOrigin.label;
      } else {
        chip.innerHTML = `<span aria-hidden="true">${srcOrigin.icon}</span><span>${esc(srcOrigin.label)}</span>`;
      }
    }
  };
  form._syncAllSourceChips = syncAllSourceChips;

  form.querySelector(`[name="device_id"]`)?.addEventListener("change", () => {
    for (const el of form.querySelectorAll("[data-inherited-val]")) {
      const inherited = el.dataset.inheritedVal || "";
      if (!inherited) continue;
      const input = el.matches("input, textarea, select") ? el : el.querySelector("input, textarea, select");
      const fname = input?.name?.replace(/^(in:|sess:)/, "") || "";
      if (RECIPIENT_FIELDS.has(fname)) continue; // Never silently alter manual/selected recipients
      if (input && input.value === inherited) {
        input.value = "";
        input.placeholder = "Uses the selected phone's account";
        delete el.dataset.inheritedVal;
      }
    }
  });

  const syncAssertionVisibility = () => {
    const checkSel = $(`[name="check"]`, form);
    if (!checkSel) return;
    const mode = checkSel.value || "manual";
    const tWrap = $("#sc-assert-target-wrap", form);
    const tLbl = $("#sc-assert-target-lbl", form);
    const note = $("#sc-check-note", form);
    if (tWrap) tWrap.hidden = !["contains", "equals"].includes(mode);
    if (tLbl) tLbl.textContent = mode === "equals" ? "Require equals" : "Require contains";
    if (note) {
      note.textContent = mode === "manual"
        ? "Completing without error marks outcome as requiring operator review."
        : (mode === "true" || mode === "false")
          ? `Outcome is verified automatically only when action returns ${mode}.`
          : `Outcome is verified automatically against the returned value.`;
    }
  };
  const syncOverrideCounters = () => {
    const count = form._activeOverrides.size;
    const badge = $("#sc-ovr-summary-badge", form);
    const foot = $("#sc-foot-status", form);
    if (badge) {
      badge.innerHTML = count
        ? `<span class="ic-inherit-badge ic-override-badge">${count} override${count > 1 ? "s" : ""}</span>`
        : "Using defaults";
    }
    if (foot) {
      foot.textContent = count ? `${count} override${count > 1 ? "s" : ""} active` : "Scenario defaults inherited";
    }
  };
  bindUnavailableParamRemoval(form);
  const bindTokenWrap = (wrap) => {
    syncMagicVarDisplay(wrap, form._resolvedContext?.variables);
    const inp = $(".ic-sc-token-input", wrap);
    if (inp) {
      inp.addEventListener("input", () => {
        const val = inp.value.trim();
        const defVal = wrap.dataset.defaultVal ?? "";
        const info = formatMagicVarInfo(val, form._resolvedContext?.variables);
        wrap.classList.toggle("ic-sc-token-empty", val === "");
        wrap.classList.toggle("ic-sc-token-override", Boolean(val && defVal !== "" && val !== defVal && !info));
        wrap.classList.remove("ic-sc-token-var", "ic-sc-token-gen");
        if (info) wrap.classList.add(info.cssClass);
        autosizeTokenInput(inp);
        form._syncAllSourceChips?.();
      });
      inp.addEventListener("blur", () => {
        syncMagicVarDisplay(wrap, form._resolvedContext?.variables);
        form._syncAllSourceChips?.();
      });
      inp.addEventListener("keydown", (kev) => {
        if (kev.key === "Enter" && inp.tagName === "INPUT") {
          kev.preventDefault();
          form.requestSubmit();
        }
      });
    }
    const badge = $(".ic-sc-var-badge", wrap);
    if (badge && inp) {
      badge.addEventListener("click", (ev) => {
        if (ev.target.closest("[data-clear-var]")) return;
        badge.hidden = true;
        inp.hidden = false;
        inp.focus();
      });
    }
  };
  form._syncAssertionVisibility = syncAssertionVisibility;
  form._syncOverrideCounters = syncOverrideCounters;
  form._bindTokenWrap = bindTokenWrap;
  form._fieldMap = fieldMap;
  form._syncRouteSubgroupBadge = () => {
    const grp = $(`details.ic-sc-subgrp[data-field-group="route_matching"]`, form);
    const badgeEl = $("#sc-subgrp-badge", form);
    if (!grp || !badgeEl) return;
    const inps = $$(".ic-sc-token-input", grp);
    const miss = inps.filter((el) => !String(el.value || "").trim()).length;
    badgeEl.className = `ic-subgrp-badge ${miss ? "ic-subgrp-warn" : "ic-subgrp-ok"}`;
    badgeEl.textContent = miss ? `${miss} missing` : "Matched";
  };
  syncAssertionVisibility();

  const syncConditionalParams = () => {
    for (const f of fields) {
      const vw = f.presentation?.visible_when;
      if (f.required || !vw || !Array.isArray(vw.all)) continue;
      const row = $(`[data-primary-row="in:${CSS.escape(f.name)}"]`, form);
      if (!row) continue;
      const show = vw.all.every((cond) => {
        const ctrl = $(`[name="in:${CSS.escape(cond.field)}"]`, form);
        const cur = ctrl ? String(ctrl.value || "") : "";
        if ("not_equals" in cond) return cur !== String(cond.not_equals);
        if ("equals" in cond) return cur === String(cond.equals);
        return true;
      });
      row.hidden = !show;
    }
  };
  syncConditionalParams();
  form.addEventListener("change", (ev) => {
    if (ev.target?.name === "check") syncAssertionVisibility();
    if (ev.target?.classList?.contains("ic-sc-token-select")) {
      ev.target.closest(".ic-sc-token-wrap")?.classList.toggle("ic-sc-token-empty", ev.target.value === "");
    }
    syncConditionalParams();
  });

  const devSel = $(`[name="device_id"]`, form);
  if (devSel) {
    devSel.addEventListener("change", async () => {
      const devObj = state.devices.find((d) => d.id === devSel.value);
      const dot = $(`.ic-sc-phone-pill .ic-node-dot`, form);
      const pill = $(`.ic-sc-phone-pill`, form);
      const tip = devObj ? `${devObj.alias} · ${devObj.state === "device" ? "online" : "offline"} · Serial: ${devObj.serial || "—"}` : "Select executing phone";
      if (dot) {
        dot.className = `ic-node-dot ${devObj?.state === "device" ? "ic-dot-ok" : "ic-dot-off"}`;
        dot.title = tip;
      }
      if (pill) pill.title = tip;
      const liveInputs = {};
      for (const [k, v] of new FormData(form).entries()) {
        if (k.startsWith("in:") && String(v).trim() !== "") liveInputs[k.slice(3)] = String(v);
      }
      const cloneScn = {
        ...state.scenario,
        nodes: state.scenario.nodes.map((n) => (n.id === nodeId ? { ...n, device_id: devSel.value, inputs: liveInputs } : n)),
      };
      try {
        form._resolvedContext = await api("scenarios/resolve-node", { scenario: cloneScn, node_id: nodeId });
        const stripWrap = $("#sc-acct-strip-wrap", form);
        if (stripWrap) stripWrap.innerHTML = buildAccountStripHtml(form._resolvedContext);
        const warnWrap = $("#sc-recip-warn-wrap", form);
        if (warnWrap) warnWrap.innerHTML = buildRecipWarningHtml(form._resolvedContext);
        const dl = $("#ic-recipient-suggestions", form);
        if (dl && form._resolvedContext?.recipient_suggestions) {
          dl.innerHTML = form._resolvedContext.recipient_suggestions.map((s) => `<option value="${esc(s.value)}"></option>`).join("");
        }
        form._syncAllSourceChips?.();
        positionNodeCard(nodeId);
      } catch { /* keep previous context on network error */ }
    });
  }
  for (const wrap of $$(".ic-sc-token-wrap", form)) {
    bindTokenWrap(wrap);
  }

  card.hidden = false;
  positionNodeCard(nodeId);
  captureNodeCardCleanSnapshot();
  $(`details.ic-sc-details`, form)?.addEventListener("toggle", () => positionNodeCard(nodeId));
  const routeSubgrp = $(`details.ic-sc-subgrp[data-field-group="route_matching"]`, form);
  if (routeSubgrp) {
    routeSubgrp.addEventListener("toggle", () => positionNodeCard(nodeId));
    form.addEventListener("input", (ev) => {
      if (routeSubgrp.contains(ev.target)) form._syncRouteSubgroupBadge?.();
    });
  }
  if (opts.focusField) {
    const targetInput = $(`[name="in:${CSS.escape(opts.focusField)}"]`, form) ||
      $(`[name="sess:${CSS.escape(opts.focusField)}"]`, form) ||
      $(`[name="${CSS.escape(opts.focusField)}"]`, form);
    if (targetInput) {
      const wrap = targetInput.closest(".ic-sc-token-wrap");
      if (wrap) {
        const b = $(".ic-sc-var-badge", wrap);
        if (b) b.hidden = true;
        targetInput.hidden = false;
      }
      targetInput.focus();
    }
  }
}

function openOverridePicker(anchorBtn) {
  const opop = $("#override-picker-pop");
  const vp = $("#canvas-viewport");
  const form = $("#node-config-form");
  if (!opop || !vp || !form) return;
  closePopovers("override-picker-pop");

  const cat = form._overrideCatalog || [];
  const active = form._activeOverrides || new Set();
  const avail = cat.filter((item) => !active.has(item.key));

  const renderList = (query = "") => {
    const q = query.trim().toLowerCase();
    const filtered = avail.filter((item) =>
      !q || item.label.toLowerCase().includes(q) || item.group.toLowerCase().includes(q) || item.key.toLowerCase().includes(q)
    );
    const listEl = $("#ovr-picker-list", opop);
    if (!listEl) return;
    if (!filtered.length) {
      listEl.innerHTML = `<div class="ic-muted" style="padding:6px;">${avail.length ? "No matching settings." : "All settings are already overridden."}</div>`;
      return;
    }
    let lastGrp = "";
    listEl.innerHTML = filtered.map((item) => {
      const hdr = item.group !== lastGrp ? `<div class="ic-var-sec-title">${esc(item.group)}</div>` : "";
      lastGrp = item.group;
      return `${hdr}<button type="button" class="ic-var-item" data-pick-override="${esc(item.key)}">` +
        `<div class="ic-var-item-top"><strong>${esc(item.label)}</strong><span class="ic-var-type">${esc(item.inherited)}</span></div>` +
        `</button>`;
    }).join("");
  };

  opop.innerHTML = `<input type="search" id="ovr-picker-search" class="ic-ovr-search" placeholder="Search settings to override..." aria-label="Search settings to override"><div id="ovr-picker-list"></div>`;
  renderList("");
  $("#ovr-picker-search", opop)?.addEventListener("input", (ev) => renderList(ev.target.value));
  opop.onclick = (ev) => {
    const pick = ev.target.closest("[data-pick-override]");
    if (!pick) return;
    const key = pick.dataset.pickOverride;
    form._activeOverrides.add(key);
    const html = form._renderOverrideRow(key);
    const list = $("#sc-ovr-list", form);
    if (html && list) {
      list.insertAdjacentHTML("beforeend", html);
      const newRow = list.lastElementChild;
      for (const w of $$(".ic-sc-token-wrap", newRow)) form._bindTokenWrap(w);
      if (key === "assertions") form._syncAssertionVisibility();
      form._syncOverrideCounters();
      syncNodeCardDirtyIndicator();
      const firstInp = $("input,select,textarea", newRow);
      firstInp?.focus();
    }
    opop.hidden = true;
    positionNodeCard(form.dataset.nodeId);
  };

  const bRect = anchorBtn.getBoundingClientRect();
  const vpRect = vp.getBoundingClientRect();
  opop.hidden = false;
  const popW = 310;
  opop.style.left = `${Math.round(Math.max(12, Math.min(vpRect.width - popW - 12, bRect.left - vpRect.left)))}px`;
  let top = bRect.bottom - vpRect.top + 4;
  if (top + 280 > vpRect.height) top = Math.max(60, bRect.top - vpRect.top - 290);
  opop.style.top = `${Math.round(top)}px`;
  $("#ovr-picker-search", opop)?.focus();
}

function openInheritedSettingsModal(nodeId) {
  const node = state.scenario.nodes.find((n) => n.id === nodeId);
  const form = $("#node-config-form");
  const resolved = form?._resolvedContext;
  if (!node || !resolved) return;
  const app = state.apps[node.app_id];
  const pol = resolved.policies || {};
  const src = resolved.sources || {};
  const failLabels = { stop: "Stop scenario", continue: "Continue other branches", skip_dependents: "Skip dependents" };

  const rows = [
    ["Wait before starting", `${(Number(pol.delay_before_ms || 0) / 1000)} seconds`, src.delay_before_ms?.label || "Scenario default"],
    ["Timeout", `${pol.timeout_s ?? 120} seconds`, src.timeout_s?.label || "Scenario default"],
    ["Retries", `${pol.max_attempts ?? 1} attempt${pol.max_attempts === 1 ? "" : "s"} (${pol.backoff_ms ?? 500}ms interval)`, src.max_attempts?.label || "Scenario default"],
    ["On failure", failLabels[pol.on_failure] || pol.on_failure, src.on_failure?.label || "Scenario default"],
    ["Outcome check", node.assertions?.check === "manual" ? "Operator review" : (node.assertions?.check || "Operator review"), node.assertions?.check !== "manual" ? "Action override" : "Default"],
    ["Capture screenshot", pol.capture_screenshot ? "Yes" : "No", src.capture_screenshot?.label || "Scenario default"],
    ["Record GTL log", pol.record_gtl ? "Yes" : "No", src.record_gtl?.label || "Scenario default"],
    ["Enforce pinned app version", pol.require_app_version ? "Yes" : "No", src.require_app_version?.label || "Scenario default"],
  ];
  for (const sf of app?.session_fields || []) {
    const val = resolved.session_inputs?.[sf.name] || "—";
    const s = src[`session:${sf.name}`]?.label || "Profile";
    rows.push([sf.label, val, s]);
  }
  const act = app?.actions.find((a) => a.id === node.action_id);
  for (const f of act?.fields || []) {
    const pm = f.presentation || {};
    const val = resolved.inputs?.[f.name] || pm.default_display || "—";
    const s = src[`in:${f.name}`]?.label || (pm.default_display ? "PUMA default" : "Unset");
    rows.push([pm.display_name || f.label, val + (pm.unit ? ` ${pm.unit}` : ""), s]);
  }

  $("#aux-dialog-title").textContent = `${node.label} — Inherited & Effective Settings`;
  $("#aux-dialog-body").innerHTML = `
    <p class="ic-muted">All effective values evaluated across scenario defaults, device/app profiles, and explicit action overrides.</p>
    <table class="ic-inh-table">
      <thead><tr><th>Setting</th><th>Effective value</th><th>Source</th></tr></thead>
      <tbody>${rows.map(([k, v, s]) => `<tr><td><strong>${esc(k)}</strong></td><td>${esc(v)}</td><td><span class="ic-inherit-badge">${esc(s)}</span></td></tr>`).join("")}</tbody>
    </table>
    <div class="ic-dialog-actions">
      <button type="button" id="inh-edit-defaults-btn" class="ic-btn-xs">Edit scenario &amp; profile defaults</button>
    </div>
  `;
  $("#aux-dialog").showModal();
  $("#inh-edit-defaults-btn")?.addEventListener("click", () => {
    closeNodeCard();
    void openDefaultsModal();
  });
}

function openTechnicalInfoModal(nodeId) {
  const node = state.scenario.nodes.find((n) => n.id === nodeId);
  if (!node) return;
  if (node.kind === "blueprint") {
    const bp = node.blueprint || {};
    const snap = bp.pinned_snapshot || {};
    const stepRows = (snap.steps || []).map((st, idx) =>
      `<tr><td>${idx + 1}</td><td>${esc(st.label || st.action_id)}</td><td><span class="ic-with-logo">${appLogo(st.app_id, 14)}<code>${esc(st.app_id)}.${esc(st.action_id)}</code></span></td><td>${esc(st.role_id || "primary")}</td></tr>`
    ).join("");
    $("#aux-dialog-title").textContent = `${node.label} — Blueprint Specification`;
    $("#aux-dialog-body").innerHTML = `
      <div class="ic-field"><label>Blueprint provenance &amp; version pinning</label>
        <div>Blueprint ID: <code>${esc(bp.blueprint_id || snap.id || "—")}</code> · Instance mode: <code>${esc(bp.instance_mode || "linked")}</code></div>
        <div>Version: <code>v${esc(bp.version || snap.version || "1.0")}</code> (rev ${bp.revision || snap.revision || 1})</div>
        <div>Content SHA-256: <code>${esc(bp.content_hash || snap.content_hash || "—")}</code></div>
        <div>Required capabilities: <code>${esc((snap.required_capabilities || []).join(", ") || "—")}</code></div>
      </div>
      <div class="ic-field"><label>Constituent steps (${(snap.steps || []).length})</label>
        <table class="ic-inh-table"><thead><tr><th>#</th><th>Step</th><th>PUMA Action</th><th>Role</th></tr></thead><tbody>${stepRows}</tbody></table>
      </div>
      <div class="ic-dialog-actions">
        <button type="button" id="bp-tech-export-btn" class="ic-pill">Export PUMABP1 / JSON</button>
      </div>
    `;
    $("#aux-dialog").showModal();
    $("#bp-tech-export-btn")?.addEventListener("click", () => {
      void openExportBlueprintModal(bp.blueprint_id || snap.id, bp.revision || 0);
    });
    return;
  }
  const app = state.apps[node.app_id];
  const act = app?.actions.find((a) => a.id === node.action_id);
  const stSpec = state.stateModels?.[node.app_id]?.actions?.[node.action_id];
  const dev = state.devices.find((d) => d.id === node.device_id);
  const out = act?.output;

  const fieldRows = (act?.fields || []).map((f) => {
    const pm = f.presentation || {};
    return `<tr><td><code>${esc(f.name)}</code></td><td>${esc(f.kind)}${f.required ? " *" : ""}</td><td>${esc(pm.category || "behavioural")} / ${esc(pm.placement || "primary")}</td><td><code>${esc(f.default ?? "—")}</code></td></tr>`;
  }).join("");

  $("#aux-dialog-title").textContent = `${node.label} — Technical Information`;
  $("#aux-dialog-body").innerHTML = `
    <div class="ic-field"><label>Implementation</label>
      <div>Module: <code>${esc(app?.module || "—")}.${esc(app?.class_name || "")}</code></div>
      <div>Action ID: <code>${esc(node.action_id)}</code> · Node ID: <code>${esc(node.id)}</code></div>
      <div>Commit: <code>${esc((app?.commit || "").slice(0, 12) || "—")}</code> · App version: <code>${esc(app?.version || "—")}</code></div>
      <div>Phone: ${esc(dev?.alias || "Unassigned")} (<code>${esc(dev?.serial || "—")}</code>)</div>
    </div>
    <div class="ic-field"><label>StateGraph contract</label>
      <div>${stSpec ? `<code>${esc(stSpec.entry_state || stSpec.navigation_mode)}</code> → <code>${esc(stSpec.end_state || "—")}</code> (effect: <code>${esc(stSpec.effect)}</code>)` : "No StateGraph metadata"}</div>
    </div>
    <div class="ic-field"><label>Return / Output contract</label>
      <div>${out?.has_output ? `<strong>${esc(out.label)}</strong> (<code>${esc(out.return_type)}</code>) — ${esc(out.description || "")}` : `No typed output (<code>${esc(act?.return_type || "unknown")}</code>)`}</div>
    </div>
    ${fieldRows ? `<div class="ic-field"><label>Parameter schema</label><table class="ic-inh-table"><thead><tr><th>Python arg</th><th>Type</th><th>Presentation</th><th>Default</th></tr></thead><tbody>${fieldRows}</tbody></table></div>` : ""}
    ${node.advanced?.notes ? `<div class="ic-field"><label>Selector / execution notes</label><pre class="ic-log-pre" style="max-height:140px;">${esc(node.advanced.notes)}</pre></div>` : ""}
  `;
  $("#aux-dialog").showModal();
}

function openCardMoreMenu(anchorEl, nodeId) {
  const pop = $("#card-more-pop");
  const vp = $("#canvas-viewport");
  if (!pop || !vp) return;
  const willOpen = pop.hidden;
  closePopovers(willOpen ? "card-more-pop" : "");
  if (!willOpen) {
    $("#node-card-more")?.setAttribute("aria-expanded", "false");
    return;
  }
  pop.innerHTML = `
    <button type="button" class="ic-menu-item" data-cm-action="inherited">View inherited settings</button>
    <button type="button" class="ic-menu-item" data-cm-action="defaults">Edit scenario &amp; profile defaults</button>
    <button type="button" class="ic-menu-item" data-cm-action="tech">Technical information</button>
    <div class="ic-menu-sep"></div>
    <button type="button" class="ic-menu-item ic-menu-danger" data-cm-action="delete">Delete action</button>
  `;
  pop.onclick = (ev) => {
    const btn = ev.target.closest("[data-cm-action]");
    if (!btn) return;
    pop.hidden = true;
    $("#node-card-more")?.setAttribute("aria-expanded", "false");
    const actName = btn.dataset.cmAction;
    if (actName === "inherited") {
      openInheritedSettingsModal(nodeId);
    } else if (actName === "defaults") {
      requestCloseNodeCard(() => void openDefaultsModal());
    } else if (actName === "tech") {
      openTechnicalInfoModal(nodeId);
    } else if (actName === "delete") {
      state.selectedNodes = new Set([nodeId]);
      deleteSelected();
      closeNodeCard();
    }
  };
  const r = anchorEl.getBoundingClientRect();
  const vpR = vp.getBoundingClientRect();
  pop.hidden = false;
  $("#node-card-more")?.setAttribute("aria-expanded", "true");
  pop.style.left = `${Math.round(Math.max(12, Math.min(vpR.width - 232, r.right - vpR.left - 220)))}px`;
  pop.style.top = `${Math.round(Math.max(54, r.bottom - vpR.top + 4))}px`;
}

function autoArrange() {
  if (guardMatchingRunOverlayEdit("rearrange nodes")) return;
  const nodes = state.scenario.nodes;
  if (!nodes.length) return;
  snapshotHistory();
  const indeg = Object.fromEntries(nodes.map((n) => [n.id, 0]));
  const adj = Object.fromEntries(nodes.map((n) => [n.id, []]));
  for (const e of state.scenario.edges) {
    if (adj[e.from] && e.to in indeg) {
      adj[e.from].push(e.to);
      indeg[e.to]++;
    }
  }
  const layer = {};
  let q = nodes.filter((n) => indeg[n.id] === 0).map((n) => n.id);
  let col = 0;
  const seen = new Set();
  while (q.length) {
    const next = [];
    q.forEach((id, row) => {
      seen.add(id);
      layer[id] = { col, row };
      for (const nxt of adj[id]) {
        indeg[nxt]--;
        if (indeg[nxt] === 0) next.push(nxt);
      }
    });
    q = next;
    col++;
  }
  const cols = new Map();
  let extraRow = 0;
  for (const n of nodes) {
    const pos = layer[n.id] || { col, row: extraRow++ };
    if (!cols.has(pos.col)) cols.set(pos.col, []);
    cols.get(pos.col).push({ node: n, row: pos.row });
  }
  const colNums = Array.from(cols.keys()).sort((a, b) => a - b);
  const density = typeof effectiveNodeDensity === "function" ? effectiveNodeDensity() : "detailed";
  const vGap = density === "technical" ? 52 : (density === "compact" ? 28 : 36);
  const hGap = density === "technical" ? 80 : 64;
  let curX = 90;
  for (const c of colNums) {
    const entries = cols.get(c).sort((a, b) => a.row - b.row);
    let maxW = density === "technical" ? 280 : 210;
    let curY = 130;
    for (const { node: n } of entries) {
      const el = $(`.ic-node[data-node-id="${CSS.escape(n.id)}"]`);
      const fallbackW = n.kind === "blueprint"
        ? (n.blueprint?.expanded ? (density === "technical" ? 360 : 310) : 250)
        : (density === "technical" ? 280 : 200);
      const fallbackH = n.kind === "blueprint"
        ? (n.blueprint?.expanded ? (density === "technical" ? 280 : 220) : (density === "technical" ? 156 : 112))
        : (density === "technical" ? 176 : 96);
      const w = el?.offsetWidth || fallbackW;
      const h = el?.offsetHeight || fallbackH;
      maxW = Math.max(maxW, w);
      n.x = curX;
      n.y = curY;
      curY += h + vGap;
    }
    curX += maxW + hGap;
  }
  renderCanvas();
}

async function saveCurrentScenario() {
  const button = $("#save-btn");
  if (button.disabled) return;
  const scenario = state.scenario;
  scenario.name = $("#scenario-name").value.trim() || "Untitled scenario";
  const snapshot = JSON.stringify(scenario);
  button.disabled = true;
  try {
    const payload = (scenario.id && Number(scenario.revision) > 0)
      ? { ...scenario, expected_revision: Number(scenario.revision) }
      : scenario;
    const saved = await api("scenarios", payload);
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
    markScenarioClean();
    renderCanvas();
    playSound("interface", "save");
    toast(`Saved "${saved.name}" (r${saved.revision}).`);
    return saved;
  } catch (err) {
    if (err && err.status === 409) {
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
  const val = await api("scenarios/validate", { ...state.scenario, require_live_devices: false });
  if (JSON.stringify(state.scenario) !== snapshot) return val;
  state.lastValidation = val;
  state.nodeIssues = val.node_issues || {};
  state.nodeFixes = val.node_fixes || {};
  renderCanvas();
  if (!silent) {
    showValidationDialog(val);
  }
  return val;
}

function openAboutModal() {
  const dlg = $("#aux-dialog");
  dlg?.classList.remove("ic-dialog-wide", "ic-dialog-wide-bp", "ic-dialog-wide-exec", "ic-dialog-wide-runs");
  const cfg = state.config || {};
  const native = cfg.native_distribution || {};
  const modeLabel = cfg.preview
    ? "Demonstration mode (isolated synthetic profile; physical dispatch disabled)"
    : native.revision
      ? "Normal practitioner mode (Native PUMA verified)"
      : "Workspace mode";
  const pumaPin = native.version
    ? `${native.version} (${String(native.revision || "").slice(0, 8)})`
    : (cfg.pin || "Unknown");
  const platforms = Array.isArray(cfg.supported_platforms) && cfg.supported_platforms.length
    ? cfg.supported_platforms.join("; ")
    : "Windows x64 (Python 3.12)";
  $("#aux-dialog-title").textContent = "About PUMA Canvas & compatibility";
  $("#aux-dialog-body").innerHTML = `
    <p class="ic-muted">Independent visual companion for forensic ground-truth experiment design alongside official NFI PUMA. Experimental alpha — not an official NFI product or formal validation guarantee.</p>
    <div class="ic-layer-card">
      <div class="ic-layer-head"><strong>Runtime &amp; versions</strong></div>
      <div class="ic-muted">Canvas version: <code>${esc(cfg.app_version || "0.1.0-alpha.1")}</code></div>
      <div class="ic-muted">Native PUMA pin: <code>${esc(pumaPin)}</code></div>
      <div class="ic-muted">Active mode: <strong>${esc(modeLabel)}</strong></div>
      <div class="ic-muted">Supported platforms: ${esc(platforms)}</div>
    </div>
    <div class="ic-layer-card">
      <div class="ic-layer-head"><strong>Known compatibility limitations</strong></div>
      <ul style="margin:6px 0 0 18px;padding:0;font-size:12px;color:#3f3f46;">
        <li><strong>Android:</strong> Physical-device execution tested on a Motorola Moto G32 running Android 13. Wider device and application compatibility has not been established.</li>
        <li><strong>iOS:</strong> Action catalogue included. Physical-device execution has not been tested for this release.</li>
        <li><strong>Google Maps:</strong> Upstream <code>pumapy 7.1.0</code> pins <code>26.47.00</code>; Google Maps <code>26.49.00</code> fails <code>home_state</code> detection.</li>
        <li><strong>Motorola Android 13 Settings &amp; messaging:</strong> Verify app version pins and test accounts locally before relying on automation.</li>
        <li><strong>Execution &amp; verification:</strong> Sequential worker queue only; runner return never implies independent forensic verification.</li>
      </ul>
    </div>
    <div class="ic-layer-card">
      <div class="ic-layer-head"><strong>Documentation &amp; reporting a problem</strong></div>
      <p class="ic-muted" style="margin:4px 0 0;">See <code>README.md</code>, <code>GETTING_STARTED.md</code>, <code>USER_GUIDE.md</code>, <code>KNOWN_LIMITATIONS.md</code>, <code>TROUBLESHOOTING.md</code>, and <code>SECURITY.md</code> in your Canvas installation folder.</p>
      <p class="ic-muted" style="margin:4px 0 0;">Before reporting a bug, attach Canvas version, active mode (Normal/Demo), sanitised logs, and synthetic reproduction steps — never include live case evidence, serials, or credentials.</p>
    </div>
  `;
  dlg?.showModal();
}

function showValidationDialog(val) {
  const l = val.layers || {};
  const sem = l.semantic || { valid: true, status: "valid", errors: [], warnings: [] };
  const cfg = l.configuration || { valid: true, status: "valid", errors: [], warnings: [] };
  const op = l.operational || { valid: true, ready: true, errors: [], warnings: [], devices: [] };
  state.activeFixList = [];

  const renderRows = (items, kindLabel, tone) => items.map((it) => {
    const fix = it.fix;
    const fIdx = fix ? state.activeFixList.push(fix) - 1 : -1;
    const btn = fix ? `<button type="button" class="ic-btn-xs" data-fix-idx="${fIdx}">${esc(fix.label || "Resolve")}</button>` : "";
    return `<div class="ic-check-row"><span class="ic-issue-mark ${tone === "warn" ? "ic-mark-warn" : "ic-mark-bad"}" aria-hidden="true"></span>` +
      `<span class="ic-check-copy"><strong>${esc(it.message)}</strong><span class="ic-muted">${esc(kindLabel)}</span></span>${btn}</div>`;
  }).join("");

  const renderLayer = (title, layerObj) => {
    const errs = layerObj.errors || [];
    const warns = layerObj.warnings || [];
    return `<section class="ic-check-section">` +
      `<h3>${esc(title)}</h3>` +
      (errs.length || warns.length
        ? `${renderRows(errs, "Required")}${renderRows(warns, "Warning", "warn")}`
        : `<div class="ic-muted">No unresolved checks in this layer.</div>`) +
      `</section>`;
  };

  const cfgIssues = (cfg.errors || []).length;
  const opErrs = (op.errors || []).length;
  const opWarns = (op.warnings || []).length;
  const cfgLine = cfgIssues ? `${cfgIssues} issue${cfgIssues === 1 ? "" : "s"} to resolve` : "No issues";
  const devLine = opErrs
    ? `${opErrs} blocking${opWarns ? `, ${opWarns} warning${opWarns === 1 ? "" : "s"}` : ""}`
    : opWarns ? `${opWarns} warning${opWarns === 1 ? "" : "s"}` : "Ready";

  $("#aux-dialog-title").textContent = "Scenario checks";

  $("#aux-dialog-body").innerHTML = `
    <div class="ic-check-summary">
      <div><div class="ic-check-kicker">Configuration</div><div class="ic-check-count ${cfgIssues ? "ic-check-bad" : "ic-check-ok"}">${esc(cfgLine)}</div></div>
      <div><div class="ic-check-kicker">Device readiness</div><div class="ic-check-count ${opErrs || opWarns ? "ic-check-warn" : "ic-check-ok"}">${esc(devLine)}</div></div>
    </div>
    <div class="ic-check-meta">
      <span>Logical: ${val.logical_valid ? "Valid" : "Blocked"}</span>
      <span>Operational: ${val.operational_ready ? "Ready" : "Pending"}</span>
      <span>Execution: ${esc(val.execution_status || "not_run")}</span>
      <span>Verification: ${esc(val.verification_status || "untested")}</span>
    </div>
    ${renderLayer("Compatibility", sem)}
    ${renderLayer("Required configuration", cfg)}
    ${renderLayer("Device readiness", op)}
  `;
  $("#aux-dialog").showModal();
}

function openRegisterDeviceModal(assignNodeId = "") {
  $("#aux-dialog-title").textContent = "Register offline or bench handset";
  $("#aux-dialog-body").innerHTML = `
    <p class="ic-muted">Add a target phone record so multi-device scenarios can be authored offline before ADB connection.</p>
    <div class="ic-field"><label>Phone label / alias *</label><input id="reg-dev-alias" type="text" placeholder="e.g. Moto G32 (Bench A)"></div>
    <div class="ic-field"><label>ADB serial / identifier *</label><input id="reg-dev-serial" type="text" placeholder="e.g. ZY22G00001"></div>
    <div class="ic-field"><label>Model</label><input id="reg-dev-model" type="text" placeholder="e.g. Moto G32"></div>
    <div class="ic-dialog-actions">
      <button type="button" id="reg-dev-save-btn" data-assign-node="${esc(assignNodeId)}" class="ic-pill ic-pill-run">Register phone</button>
    </div>
  `;
  $("#aux-dialog").showModal();
}

async function applyFix(fix) {
  if (!fix) return;
  if ($("#aux-dialog").open && !["register_device", "manage_apps", "repair_commission"].includes(fix.kind)) {
    $("#aux-dialog").close();
  }
  if (fix.kind === "insert_suggestion" && fix.suggestion) {
    insertSuggestedIntermediate(fix.suggestion);
  } else if (fix.kind === "configure_node" && fix.node_id) {
    await openNodeConfig(fix.node_id, { focusField: fix.field || "" });
  } else if (fix.kind === "assign_device" && fix.node_id) {
    const targetNode = state.scenario.nodes.find((n) => n.id === fix.node_id);
    if (targetNode?.kind === "blueprint") {
      await openNodeConfig(fix.node_id, { focusField: fix.field || "" });
      return;
    }
    const el = $(`[data-quick-device="${CSS.escape(fix.node_id)}"]`);
    if (state.devices.length && el) {
      openQuickDevicePicker(fix.node_id, el);
    } else {
      openRegisterDeviceModal(fix.node_id);
    }
  } else if (fix.kind === "register_device") {
    openRegisterDeviceModal(fix.node_id || "");
  } else if (fix.kind === "authorize_writes") {
    snapshotHistory();
    state.scenario.defaults = { ...(state.scenario.defaults || {}), writes_authorized: true };
    renderCanvas();
    await validateCurrentScenario(true);
    toast("Authorised synthetic writes for this scenario.");
  } else if (fix.kind === "edit_profile") {
    await openDefaultsModal(fix.device_id, fix.app_id);
  } else if (fix.kind === "discover_devices") {
    $("#discover-btn")?.click();
  } else if (fix.kind === "manage_apps") {
    await openIntegrationsModal(fix.device_id || state.defaultDeviceId, fix.app_id || "", "discover");
  } else if (fix.kind === "repair_commission") {
    await openIntegrationsModal(fix.device_id || state.defaultDeviceId, fix.app_id || "", "regression");
  } else if (fix.kind === "recheck_appium") {
    try {
      const st = await api("appium");
      toast(st.ready ? "Appium UiAutomator2 server is ready." : "Appium server is not reachable yet.", !st.ready);
      await validateCurrentScenario(true);
    } catch (err) { toast(err.message, true); }
  } else if (fix.kind === "arrange_canvas") {
    autoArrange();
  } else if (fix.kind === "select_node" && fix.node_id) {
    state.selectedNodes = new Set([fix.node_id]);
    renderCanvas();
    await refreshNextCompat();
  } else if (fix.kind === "focus_inventory") {
    $("#inv-search")?.focus();
  }
}

async function refreshBootstrapCatalog() {
  const config = await api("bootstrap");
  await loadAppIconRegistry();
  installCatalog(config);
  renderDeviceControl();
  renderInventory();
  renderCanvas();
  scheduleValidation(20);
}

async function openIntegrationsModal(deviceId = "", appId = "", tab = "discover") {
  const did = deviceId || state.defaultDeviceId || state.devices[0]?.id || "";
  $("#aux-dialog-title").textContent = "Applications & Integrations";
  $("#aux-dialog-body").innerHTML = `<div class="ic-muted">Loading application registry & device packages…</div>`;
  $("#aux-dialog").showModal();

  let disc = { device: null, supported: [], version_mismatches: [], unsupported: [], total_registered_apps: state.appIds.length };
  try {
    disc = await api(`integrations${did ? `?device_id=${encodeURIComponent(did)}` : ""}`);
  } catch { /* fallback */ }

  const devOpts = state.devices.length
    ? state.devices.map((d) => `<option value="${esc(d.id)}"${d.id === (disc.device?.id || did) ? " selected" : ""}>${esc(d.alias)} (${esc(d.state)})</option>`).join("")
    : `<option value="">No registered devices</option>`;
  const targetApp = appId && state.apps[appId] ? appId : (state.selectedAppId || state.appIds[0] || "");
  const appOpts = state.appIds.map((aid) => {
    const app = state.apps[aid];
    const origin = ["Native", "Custom"].includes(app.integration_class) ? ` · ${app.integration_class}` : "";
    return `<option value="${esc(aid)}"${aid === targetApp ? " selected" : ""}>${esc(app.name)} (${esc(app.version)})${origin}</option>`;
  }).join("");

  const nativeOnly = Boolean(state.config.native_distribution?.revision);
  const scopeNote = nativeOnly
    ? '<p class="ic-capability-note"><strong>Native-only profile.</strong> Contains pinned official NFI PUMA integrations. Custom imports require a separate research workspace. Native integrations are protected from removal.</p>'
    : '<p class="ic-capability-note"><strong>Research profile.</strong> Custom integrations are attributed separately. Native integrations are protected from removal.</p>';

  const renderDiscover = () => {
    const supRows = (disc.supported || []).map((s) =>
      `<div class="ic-issue-row"><span class="ic-with-logo">${appLogo(s.app_id, 16)}<span><strong>${esc(s.name)}</strong> · installed <code>${esc(s.installed_version)}</code> (pinned <code>${esc(s.pinned_version)}</code>)</span></span>` +
      `<span class="ic-badge-pill">${s.matched ? "matched" : "drift"}</span></div>`
    ).join("");
    const unsupRows = (disc.unsupported || []).map((u) =>
      `<div class="ic-issue-row"><span class="ic-with-logo">${appLogo(u.package, 16)}<span><strong>${esc(u.name)}</strong> <code>${esc(u.package)}</code> (${esc(u.installed_version)})</span></span>` +
      `<button type="button" class="ic-btn-xs" data-int-scaffold="${esc(u.package)}" data-int-name="${esc(u.name)}" data-int-ver="${esc(u.installed_version)}"${nativeOnly ? ' disabled aria-disabled="true" title="Custom scaffolding requires a separate research workspace"' : ""}>${nativeOnly ? "Native-only" : "Scaffold"}</button></div>`
    ).join("");
    return `
      <div class="ic-field"><label>Inspect phone packages</label><select id="int-dev-select">${devOpts}</select></div>
      ${scopeNote}
      <div class="ic-layer-card"><div class="ic-layer-head"><span>Unsupported installed apps (${(disc.unsupported || []).length})</span></div>
        ${unsupRows || `<div class="ic-muted">No unsupported third-party packages scanned on this phone.</div>`}
      </div>
      <div class="ic-layer-card"><div class="ic-layer-head"><span>Supported on phone (${(disc.supported || []).length})</span><span class="ic-muted">${disc.total_registered_apps} total in registry</span></div>
        ${supRows || `<div class="ic-muted">No package scan recorded for this phone yet.</div>`}
      </div>
      <div id="int-scaffold-out"></div>
    `;
  };

  const renderBundles = () => `
    <div class="ic-layer-card">
      <div class="ic-layer-head"><span>${nativeOnly ? "Export Native integration" : "Export or remove integration"}</span></div>
      ${scopeNote}
      <div class="ic-field"><label class="ic-with-logo"><span data-app-icon-for="int-bundle-app">${appLogo(targetApp, 16)}</span><span>Registered application</span></label><select id="int-bundle-app">${appOpts}</select></div>
      <div class="ic-dialog-actions">
        <button type="button" id="int-export-btn" class="ic-btn-xs">Export JSON bundle</button>
        <button type="button" ${nativeOnly ? "hidden" : ""} id="int-remove-btn" class="ic-btn-xs">Remove</button>
      </div>
    </div>
    <div class="ic-layer-card" ${nativeOnly ? "hidden" : ""}>
      <div class="ic-layer-head"><span>Import approved bundle (.json)</span></div>
      <textarea id="int-import-json" rows="5" placeholder='Paste exported bundle or integration manifest JSON...'></textarea>
      <div class="ic-dialog-actions">
        <button type="button" id="int-import-btn" class="ic-pill ic-pill-run">Import &amp; register</button>
      </div>
    </div>
    ${nativeOnly ? `<div class="ic-layer-card"><div class="ic-layer-head"><span>Custom integration import &amp; removal restricted</span></div><p class="ic-muted" style="margin:6px 0 0;">This Native-only profile runs pinned NFI PUMA integrations exclusively. Importing third-party bundles or removing Native integrations is disabled here.</p></div>` : ""}
  `;

  const renderRegression = () => {
    const selApp = state.apps[targetApp] || state.apps[state.appIds[0]];
    const actOpts = (selApp?.actions || []).map((a) => `<option value="${esc(a.id)}">${esc(a.label)}</option>`).join("");
    return `
      <div class="ic-layer-card">
        <div class="ic-layer-head"><span>Version alignment &amp; physical compatibility tests</span></div>
        <div class="ic-field"><label class="ic-with-logo"><span data-app-icon-for="int-reg-app">${appLogo(targetApp, 16)}</span><span>Application</span></label><select id="int-reg-app">${appOpts}</select></div>
        <div class="ic-field"><label>Device</label><select id="int-reg-dev">${devOpts}</select></div>
        <div class="ic-field"><label>Physical test scope</label>
          <select id="int-test-scope">
            <option value="scenario">Actions used in current scenario</option>
            <option value="single">Single action</option>
            <option value="all_eligible">All eligible actions (safe read-only unless authorised)</option>
          </select>
        </div>
        <div class="ic-field" id="int-test-action-wrap" hidden><label>Target action</label><select id="int-test-action">${actOpts}</select></div>
        <label class="ic-field-inline"><input id="int-allow-drift" type="checkbox"> Allow exploratory testing on drifted build (retains pin)</label>
        <label class="ic-field-inline"><input id="int-confirm-artefacts" type="checkbox"> Authorise device state changes, synthetic artefacts &amp; writes</label>
        <div class="ic-dialog-actions">
          <button type="button" id="int-run-reg-btn" class="ic-btn-xs">Check contract &amp; drift</button>
          <button type="button" id="int-run-compat-btn" class="ic-pill ic-pill-run">Run compatibility test</button>
          <button type="button" id="int-commission-btn" class="ic-btn-xs">Generate repair commission</button>
        </div>
      </div>
      <div id="int-reg-out"></div>
    `;
  };

  $("#aux-dialog-body").innerHTML = `
    <div class="ic-tab-row">
      <button type="button" class="ic-btn-xs ic-tab-btn" data-int-tab="discover" aria-pressed="${tab === "discover"}">Discover</button>
      <button type="button" class="ic-btn-xs ic-tab-btn" data-int-tab="import" aria-pressed="${tab === "import"}">Import / Export</button>
      <button type="button" class="ic-btn-xs ic-tab-btn" data-int-tab="upstream" aria-pressed="false">Upstream updates</button>
      <button type="button" class="ic-btn-xs ic-tab-btn" data-int-tab="regression" aria-pressed="${tab === "regression"}">Version &amp; Regression</button>
    </div>
    <div data-int-panel="discover"${tab === "discover" ? "" : " hidden"}>${renderDiscover()}</div>
    <div data-int-panel="import"${tab === "import" ? "" : " hidden"}>${renderBundles()}</div>
    <section data-int-panel="upstream" hidden><p class="ic-muted">Loading update status…</p></section>
    <div data-int-panel="regression"${tab === "regression" ? "" : " hidden"}>${renderRegression()}</div>
  `;
}

function openStepRunConfirmDialog(exploratoryFingerprint = "") {
  if (state.config?.preview) {
    toast("Preview mode disables physical device execution (connect handsets & Appium in live mode).", true);
    return;
  }
  $("#aux-dialog-title").textContent = "Step through scenario on physical handset";
  $("#aux-dialog-body").innerHTML = `
    <p>Stepping executes real PUMA actions one box at a time and <strong>creates real ground-truth runs &amp; artefacts</strong> on the assigned handsets.</p>
    ${exploratoryFingerprint ? "<p><strong>Exploratory version drift:</strong> the original scenario runs without promoting compatibility verification.</p>" : ""}
    <label class="ic-field-inline"><input type="checkbox" id="test-confirm-real"> I confirm the assigned handsets &amp; accounts are authorised and may generate real artefacts.</label>
    <div class="ic-dialog-actions">
      <button type="button" id="test-begin-btn" class="ic-pill ic-pill-run" data-exploratory-fingerprint="${esc(exploratoryFingerprint)}">Start step-through run</button>
    </div>
  `;
  $("#aux-dialog").showModal();
}

async function loadStepOperatorReview(result, target) {
  try {
    const run = await api(`runs/${encodeURIComponent(result.run_id)}`);
    if (!target.isConnected) return;
    const row = run.case_rows?.find((item) => item.id === result.result_case_id &&
      item.verification_subject_sha256 === result.result_subject_sha256);
    if (!row || run.attempt_id !== result.result_attempt_id || !run.operator_review_available) {
      target.textContent = "Operator review unavailable for this evidence snapshot.";
      return;
    }
    const current = row.operator_review;
    const labels = { confirmed: "Confirmed", contradicted: "Rejected", inconclusive: "Inconclusive" };
    target.innerHTML = `
      <p><strong>Operator review</strong> ${current ? esc(labels[current.verification_outcome] || "Inconclusive") : "Awaiting review"}</p>
      <p>${row.independent_corroboration?.corroborated ? "Independently corroborated" : "No independent corroboration"}</p>
      <form class="ic-field">
        <label>Reviewer <input name="actor" required maxlength="80" value="${esc(current?.actor || "")}"></label>
        <label>Verdict <select name="verdict" required><option value="">Choose verdict</option>
          ${Object.entries(labels).map(([value, label]) =>
            `<option value="${value}"${current?.verification_outcome === value ? " selected" : ""}>${label}</option>`).join("")}
        </select></label>
        <label>Evidence note <input name="note" maxlength="400" value="${esc(current?.observed_note || "")}"></label>
        <button class="ic-pill" type="submit">Save operator verdict</button>
      </form>`;
    target.querySelector("form").addEventListener("submit", async (event) => {
      event.preventDefault();
      const fields = new FormData(event.currentTarget);
      const button = event.currentTarget.querySelector("button");
      button.disabled = true;
      try {
        await api(`runs/${encodeURIComponent(result.run_id)}/verify-step`, {
          attempt_id: result.result_attempt_id, step_id: result.result_case_id,
          subject_sha256: result.result_subject_sha256, operator_verdict: fields.get("verdict"),
          actor: fields.get("actor"), observed_note: fields.get("note"),
        });
        result.operator_review_state = "reviewed";
        renderTestStepper();
        await loadStepOperatorReview(result, target);
      } catch (err) {
        toast(err.message, true);
      } finally {
        button.disabled = false;
      }
    });
  } catch (err) {
    target.textContent = err.message;
  }
}

function openStepInspectDialog(stepIndex = -1) {
  const results = state.activeTest?.step_results || [];
  const plan = state.activeTest?.step_plan || [];
  if (!results.length) return;
  const selIdx = stepIndex >= 0 && stepIndex < results.length ? stepIndex : results.length - 1;
  const res = results[selIdx];
  if (!res) return;
  const diag = res.diagnostics || {};
  const durTxt = diag.duration_ms != null ? `${(Number(diag.duration_ms) / 1000).toFixed(2)}s` : "—";
  const obsStatesTxt = stepObservedState(res);
  const reportedReturn = Object.hasOwn(res, "reported_returned") ? res.reported_returned : res.returned;
  const failHeadline = (diag.exception_type || diag.exception_message)
    ? `<div class="ic-fail-banner"><strong>${esc(diag.exception_type || "Execution error")}:</strong> ${esc(diag.exception_message || res.observation || "")}</div>`
    : "";
  const ints = Array.isArray(diag.interruptions) ? diag.interruptions : [];
  const intSummary = ints.length
    ? `<p class="ic-muted"><strong>Interruptions (${ints.length}):</strong> ${ints.map((it) => `${esc(it.category)} (${esc(it.action_taken)})`).join(", ")}</p>`
    : "";
  const ledgerBadge = diag.ledger_integrity?.present
    ? `<span class="ic-badge-pill">${diag.ledger_integrity.valid ? "Ledger verified" : "Ledger mismatch"} · ${Number(diag.ledger_integrity.entry_count || 0)} events</span>`
    : "";
  const failStepPos = results.findIndex((r) => r.status === "failed");
  const testStatus = state.activeTest?.status || "";
  const timelineRows = plan.map((pm, idx) => {
    const r = results[idx];
    const stepIcon = (r?.app_id || pm.app_id) ? appLogo(r?.app_id || pm.app_id, 14) : "";
    if (r) {
      const actCls = idx === selIdx ? "font-weight:700;" : "";
      const stTxt = r.status === "inconclusive" ? "needs review" : r.status;
      return `<div class="ic-issue-row" style="${actCls}">` +
        `<span class="ic-with-logo">${stepIcon}<span><strong>${idx + 1}. ${esc(pm.label)}</strong> · <code>${esc(stTxt)}</code>` +
        `${r.observation ? ` — <span class="ic-muted">${esc(r.observation.slice(0, 90))}</span>` : ""}</span></span>` +
        `<button type="button" class="ic-btn-xs" data-inspect-step-idx="${idx}">${idx === selIdx ? "Viewing" : "Inspect"}</button>` +
        `</div>`;
    }
    const haltedReason = (testStatus === "failed" || failStepPos >= 0)
      ? `Halted — skipped after step ${failStepPos >= 0 ? failStepPos + 1 : results.length} failure`
      : (testStatus === "aborted" ? "Aborted — not executed" : "Pending (step not yet reached)");
    return `<div class="ic-issue-row" style="opacity:0.7;">` +
      `<span class="ic-with-logo">${stepIcon}<span><strong>${idx + 1}. ${esc(pm.label)}</strong> · <code>${esc(testStatus === "paused" ? "pending" : "halted")}</code> — <span class="ic-muted">${esc(haltedReason)}</span></span></span>` +
      `</div>`;
  }).join("");
  const seqPanel = plan.length > 1 ? `
    <details class="ic-step-details" open>
      <summary>Sequence timeline &amp; remaining steps (${results.length}/${plan.length} executed)</summary>
      <div class="ic-details-inner">${timelineRows}</div>
    </details>
  ` : "";
  const pend = diag.pending_interruption || (diag.outcome_status === "interruption_blocked" || res.observed_state === "runtime_state_mismatch" ? {
    category: "app_popup", title: diag.exception_message || res.observation || "",
    package: diag.foreground_package || "", matched_signals: [], reason: diag.exception_message || res.observation || "",
  } : null);
  const resPanel = pend ? `
    <details class="ic-step-details" open>
      <summary>Resolve interruption (Gmail-style filter &amp; authorisation gate)</summary>
      <div class="ic-details-inner">
        <p class="ic-muted"><strong>Detected:</strong> ${esc(pend.category || "unknown")} · <code>${esc(pend.package || diag.foreground_package || "unknown package")}</code>${pend.matched_signals?.length ? ` · Signals: ${esc(pend.matched_signals.join(", "))}` : ""}</p>
        <div class="ic-field"><label>Category</label>
          <select id="int-res-category">
            ${["app_popup", "notifications", "default_app", "whats_new", "onboarding", "updates", "permissions", "consent", "session", "payments", "account", "security"]
              .map((c) => `<option value="${esc(c)}"${c === (pend.category || "app_popup") ? " selected" : ""}>${esc(c)}</option>`).join("")}
          </select>
        </div>
        <div class="ic-field"><label>Match text / title pattern</label><input id="int-res-text" type="text" value="${esc(pend.title || "")}"></div>
        <div class="ic-field"><label>Resource IDs (comma-separated, optional)</label><input id="int-res-rids" type="text" placeholder="e.g. com.app:id/promo_title"></div>
        <div class="ic-field"><label>Package scope</label><input id="int-res-pkg" type="text" value="${esc(pend.package || diag.foreground_package || "")}"></div>
        <div class="ic-field"><label>Version scope</label>
          <select id="int-res-ver-scope">
            <option value="${esc(diag.app_version || "*")}" selected>Current app version only (${esc(diag.app_version || "exact")})</option>
            <option value="*">All versions (non-sensitive dismiss rules only)</option>
          </select>
        </div>
        <div class="ic-field"><label>Resolution action</label>
          <select id="int-res-strategy">
            <option value="click_label">Dismiss by button label</option>
            <option value="deny">Deny / Decline</option>
            <option value="stop">Stop &amp; report diagnostic</option>
            <option value="manual">Pause for operator handling</option>
          </select>
        </div>
        <div class="ic-field"><label>Dismiss button label or selector</label><input id="int-res-selector" type="text" value="Not now" placeholder="Not now, Cancel, Dismiss"></div>
        <div class="ic-field"><label>Explicit authorisation ref (required for permissions/consent/account/payments)</label><input id="int-res-auth" type="text" placeholder="e.g. AUTH-TICKET-2026-01"></div>
        <label class="ic-field-inline"><input id="int-res-remember" type="checkbox"> Remember this rule for subsequent runs (non-sensitive / explicitly authorised)</label>
        <div class="ic-dialog-actions">
          <button type="button" id="int-res-apply-btn" class="ic-pill ic-pill-run" data-app-id="${esc(res.app_id || "")}" data-app-ver="${esc(diag.app_version || "")}" data-dev-id="${esc(res.device_id || "")}">Apply resolution</button>
          <button type="button" id="int-res-manual-btn" class="ic-pill">Handled manually</button>
          <button type="button" id="int-res-stop-btn" class="ic-pill">Stop execution</button>
          ${diag.ui_hierarchy_xml ? `<button type="button" id="int-res-ai-btn" class="ic-pill" data-app-id="${esc(res.app_id || "")}" data-app-ver="${esc(diag.app_version || "")}">Propose rule (optional AI)</button>` : ""}
        </div>
        <div id="int-res-status" class="ic-muted"></div>
      </div>
    </details>
  ` : "";
  const stepAppName = state.apps[res.app_id]?.name || res.app_id || "";
  const stepAppHtml = res.app_id
    ? `<p class="ic-with-logo">${appLogo(res.app_id, 22)}<strong>${esc(stepAppName)}</strong></p>`
    : "";
  $("#aux-dialog-title").textContent = `Execution step: ${res.label}`;
  $("#aux-dialog-body").innerHTML = `
    ${stepAppHtml}
    <p><strong>Execution result:</strong> <code>${esc(res.status)}</code> · <strong>Duration:</strong> ${esc(durTxt)} · <strong>Device:</strong> ${esc(res.device_alias || res.device_id)} ${ledgerBadge}</p>
    <p><strong>Predicted state:</strong> <code>${esc(res.expected_entry_state || "—")}</code> → <code>${esc(res.expected_end_state || "—")}</code><br>
       <strong>Observed state:</strong> <code>${esc(obsStatesTxt)}</code>${diag.execution_stage ? ` · <strong>Stage:</strong> <code>${esc(diag.execution_stage)}</code>` : ""}${diag.outcome_status ? ` · <strong>Reconciliation:</strong> <code>${esc(diag.outcome_status)}</code>` : ""}</p>
    ${diag.reconciliation_reason ? `<p class="ic-muted">${esc(diag.reconciliation_reason)}</p>` : ""}
    ${failHeadline}
    <p><strong>Outcome:</strong> ${esc(res.observation || "—")}</p>
    ${seqPanel}
    ${reportedReturn != null ? `<p><strong>Returned:</strong> <code>${esc(typeof reportedReturn === "string" ? reportedReturn : JSON.stringify(reportedReturn))}</code></p>` : ""}
    ${res.result_subject_sha256 ? '<div id="step-operator-review" aria-live="polite">Loading operator review…</div>' : ""}
    ${intSummary}
    ${res.screenshot_url ? `
      <div class="ic-shot-wrap">
        <img id="ic-step-shot-img" class="ic-test-shot" src="${esc(res.screenshot_url)}" alt="Captured step screenshot (click to enlarge)" title="Click to toggle enlarged view">
      </div>
    ` : ""}
    ${resPanel}
    <details class="ic-step-details">
      <summary>Technical diagnostics (Appium, version &amp; redacted inputs)</summary>
      <div class="ic-details-inner">
        <p><strong>App version:</strong> <code>${esc(diag.app_version || "—")}</code> (pinned: <code>${esc(diag.supported_version || "—")}</code>${diag.version_mode ? `, ${esc(diag.version_mode)}` : ""}) · <strong>Commit:</strong> <code>${esc((diag.commit || "").slice(0, 12) || "—")}</code> · <strong>Registry:</strong> v${Number(diag.registry_version || 1)}</p>
        ${diag.appium_error ? `<p><strong>Appium / WebDriver error:</strong></p><pre class="ic-log-pre">${esc(diag.appium_error)}</pre>` : ""}
        <p><strong>Redacted parameters:</strong></p>
        <pre class="ic-log-pre">${esc(JSON.stringify(diag.parameters || res.provenance?.resolved_inputs || {}, null, 2))}</pre>
        ${ints.length ? `<p><strong>Interruption events:</strong></p><pre class="ic-log-pre">${esc(JSON.stringify(ints, null, 2))}</pre>` : ""}
        ${diag.traceback ? `<p><strong>Exception traceback:</strong></p><pre class="ic-log-pre">${esc(diag.traceback)}</pre>` : ""}
      </div>
    </details>
    ${(diag.ui_hierarchy_xml || diag.ui_hierarchy_url) ? `
      <details class="ic-step-details">
        <summary>UI hierarchy XML</summary>
        <div class="ic-details-inner">
          ${diag.ui_hierarchy_url ? `<p><a href="${esc(diag.ui_hierarchy_url)}" target="_blank" rel="noopener">Open full UI hierarchy XML</a></p>` : ""}
          ${diag.ui_hierarchy_xml ? `<pre id="int-step-xml-pre" class="ic-log-pre">${esc(diag.ui_hierarchy_xml)}</pre>` : ""}
        </div>
      </details>
    ` : ""}
    <details class="ic-step-details">
      <summary>Ground-truth run &amp; logs${res.run_id ? ` (${esc(res.run_id)})` : ""}</summary>
      <div class="ic-details-inner">
        ${diag.gtl_log_url ? `<p><a href="${esc(diag.gtl_log_url)}" target="_blank" rel="noopener">Open full GTL log</a> · <a href="${esc(diag.gtl_log_url)}?download=1">Download GTL log</a></p>` : ""}
        <pre class="ic-log-pre">${esc(res.gtl_log || "No GTL log captured.")}</pre>
      </div>
    </details>
  `;
  const reviewTarget = $("#step-operator-review");
  if (reviewTarget) void loadStepOperatorReview(res, reviewTarget);
  $("#aux-dialog").showModal();
}

async function openDefaultsModal(prefDev = "", prefApp = "") {
  const def = state.scenario.defaults || {};
  const ipol = def.interruption_policy || {};
  const devId = prefDev || state.defaultDeviceId;
  const appId = prefApp || state.selectedAppId;
  const devsOpts = state.devices.map((d) => `<option value="${esc(d.id)}"${d.id === devId ? " selected" : ""}>${esc(d.alias)}</option>`).join("");
  const appsOpts = state.appIds.map((aid) => `<option value="${esc(aid)}"${aid === appId ? " selected" : ""}>${esc(state.apps[aid].name)}</option>`).join("");
  $("#aux-dialog-title").textContent = "Defaults & profiles";
  $("#aux-dialog-body").innerHTML = `
    <p class="ic-muted">Individual actions inherit these values unless an action overrides them.</p>
    <section class="ic-form-section">
      <h3>Scenario defaults</h3>
      <div class="ic-field-row">
        <div class="ic-field"><label>Timeout (seconds)</label><input id="def-timeout" type="number" min="5" max="600" value="${Number(def.timeout_s || 120)}"></div>
        <div class="ic-field"><label>Maximum retries</label><input id="def-retries" type="number" min="1" max="5" value="${Number(def.max_attempts || 1)}"></div>
      </div>
      <div class="ic-field"><label>On failure</label>
        <select id="def-onfail">
          <option value="stop"${def.on_failure === "stop" ? " selected" : ""}>Stop scenario</option>
          <option value="continue"${def.on_failure === "continue" ? " selected" : ""}>Continue other branches</option>
          <option value="skip_dependents"${def.on_failure === "skip_dependents" ? " selected" : ""}>Skip dependents</option>
        </select>
      </div>
      <label class="ic-switch"><span>Capture screenshots</span><input id="def-shot" type="checkbox"${def.capture_screenshot !== false ? " checked" : ""}><span class="ic-switch-ui" aria-hidden="true"></span></label>
      <label class="ic-switch"><span>Record GTL logs</span><input id="def-gtl" type="checkbox"${def.record_gtl !== false ? " checked" : ""}><span class="ic-switch-ui" aria-hidden="true"></span></label>
      <label class="ic-switch"><span>Enforce pinned app versions</span><input id="def-ver" type="checkbox"${def.require_app_version !== false ? " checked" : ""}><span class="ic-switch-ui" aria-hidden="true"></span></label>
      <label class="ic-switch"><span>Authorise synthetic writes</span><input id="def-writes" type="checkbox"${def.writes_authorized ? " checked" : ""}><span class="ic-switch-ui" aria-hidden="true"></span></label>
      <details class="ic-step-details ic-disclosure">
        <summary>Interruption handling policy</summary>
        <div class="ic-details-inner">
          <p class="ic-muted">Runtime prompts and modals. Permission dialogs are never granted automatically.</p>
          <div class="ic-field"><label>Default-app / link prompts</label>
            <select id="def-int-default-app"><option value="dismiss"${(ipol.default_app || "dismiss") === "dismiss" ? " selected" : ""}>Dismiss (Cancel / Not now)</option><option value="stop"${ipol.default_app === "stop" ? " selected" : ""}>Stop with diagnostic</option></select>
          </div>
          <div class="ic-field"><label>Notification prompts</label>
            <select id="def-int-notifications"><option value="dismiss"${(ipol.notifications || "dismiss") === "dismiss" ? " selected" : ""}>Dismiss (Not now / Don't allow)</option><option value="deny"${ipol.notifications === "deny" ? " selected" : ""}>Deny notifications</option><option value="stop"${ipol.notifications === "stop" ? " selected" : ""}>Stop with diagnostic</option></select>
          </div>
          <div class="ic-field"><label>OS permission dialogs (never blindly granted)</label>
            <select id="def-int-permissions"><option value="stop"${(ipol.permissions || "stop") === "stop" ? " selected" : ""}>Stop with diagnostic (Recommended)</option><option value="deny"${ipol.permissions === "deny" ? " selected" : ""}>Deny (Decline)</option><option value="manual"${ipol.permissions === "manual" ? " selected" : ""}>Pause for operator review</option></select>
          </div>
          <div class="ic-field"><label>What's new &amp; onboarding prompts</label>
            <select id="def-int-onboarding"><option value="dismiss"${(ipol.onboarding || "dismiss") === "dismiss" ? " selected" : ""}>Dismiss (Skip / Close)</option><option value="stop"${ipol.onboarding === "stop" ? " selected" : ""}>Stop with diagnostic</option></select>
          </div>
          <div class="ic-field"><label>Session expiry / verification prompts</label>
            <select id="def-int-session"><option value="stop"${(ipol.session || "stop") === "stop" ? " selected" : ""}>Stop with diagnostic</option><option value="manual"${ipol.session === "manual" ? " selected" : ""}>Pause for operator handling</option></select>
          </div>
          <div class="ic-dialog-actions"><button type="button" id="int-reg-manage-btn" class="ic-btn-xs">View versioned registry rules &amp; rollbacks</button></div>
          <div id="int-reg-list"></div>
        </div>
      </details>
      <div class="ic-dialog-actions"><button type="button" id="save-defaults-btn" class="ic-pill ic-pill-run">Apply defaults</button></div>
    </section>
    <section class="ic-form-section">
      <h3>Device &amp; application profile</h3>
      <div class="ic-field"><label>Phone</label><select id="prof-dev">${devsOpts}</select></div>
      <div class="ic-field"><label class="ic-with-logo"><span data-app-icon-for="prof-app">${appLogo(appId, 16)}</span><span>Application</span></label><select id="prof-app">${appsOpts}</select></div>
      <div class="ic-field"><label>Signed-in username</label><input id="prof-acct" type="text" placeholder="Test account username"></div>
      <div class="ic-field"><label>Display name</label><input id="prof-disp" type="text" placeholder="Test account display name"></div>
      <div class="ic-field"><label>Approved test contacts</label><textarea id="prof-contacts" rows="2" placeholder="One contact per line"></textarea></div>
      <label class="ic-switch"><span>Authorise writes for approved contacts</span><input id="prof-writes" type="checkbox"><span class="ic-switch-ui" aria-hidden="true"></span></label>
      <div class="ic-dialog-actions"><button type="button" id="save-profile-btn" class="ic-pill">Save profile</button></div>
    </section>
  `;
  $("#aux-dialog").showModal();
  void loadProfileIntoModal();
}

async function loadProfileIntoModal() {
  const did = $("#prof-dev")?.value;
  const aid = $("#prof-app")?.value;
  const pkg = state.apps[aid]?.package;
  if (!did || !pkg) return;
  try {
    const p = await api(`app-profile/${encodeURIComponent(did)}/${encodeURIComponent(pkg)}`);
    $("#prof-acct").value = p.account || "";
    $("#prof-disp").value = p.display || "";
    $("#prof-contacts").value = p.contacts || "";
    $("#prof-writes").checked = p.writes_authorized === true || String(p.writes_authorized || "").toLowerCase() === "true";
  } catch { /* empty profile */ }
}

function showExploratoryExecutionDialog(val, selectedIds = null) {
  const drift = (val.errors || []).filter((item) =>
    String(item.message || "").startsWith("Version drift on ") && item.fix?.kind === "repair_commission"
  );
  $("#aux-dialog-title").textContent = "Exploratory execution under version drift";
  $("#aux-dialog-body").innerHTML = `
    <p>The installed application version differs from the original integration pin. Exploratory execution runs the configured scenario, but does not establish verified compatibility.</p>
    <div class="ic-check-meta"><span>${drift.length} version-drift blocker${drift.length === 1 ? "" : "s"}</span><span>Pins and installed versions remain in execution evidence</span></div>
    <div class="ic-dialog-actions">
      <button type="button" id="drift-run-anyway-btn" class="ic-pill ic-pill-run">Run anyway (exploratory)</button>
      <button type="button" id="drift-check-btn" class="ic-pill">Check compatibility</button>
      <button type="button" id="drift-cancel-btn" class="ic-pill">Cancel</button>
    </div>
  `;
  $("#drift-run-anyway-btn").dataset.selectedIds = JSON.stringify(selectedIds || []);
  $("#drift-check-btn").dataset.driftFix = JSON.stringify(drift[0]?.fix || {});
  $("#aux-dialog").showModal();
}

async function registerReviewedBundle(bundle) {
  const review = await api("integrations/import-preview", bundle);
  if (!review.review_digest || review.disposition === "blocked") {
    toast(review.reason, true);
    return null;
  }
  const identity = [review.platform, review.package, review.integration_version].filter(Boolean).join(" · ");
  const files = (review.files || []).join(", ");
  if (!window.confirm([review.reason, identity, files,
    "Custom code runs locally when selected. Register only code you trust."].filter(Boolean).join("\n\n"))) return null;
  return api("integrations/import", { bundle, review_digest: review.review_digest });
}

async function watchCompatibility(batch, panel) {
  state.activeCompatibilityId = batch.id;
  $("#compat-stop-btn").hidden = false;
  try {
    while (["running", "cancelling"].includes(batch.state)) {
      if (panel?.isConnected) {
        const elapsed = Math.max(0, Math.floor((Date.now() - Date.parse(batch.started_at)) / 1000));
        panel.textContent = [
          batch.state === "cancelling" ? "Stopping" : batch.current_action || "Preparing compatibility test",
          Number.isFinite(elapsed) ? elapsed + "s" : "",
          batch.total ? batch.actions.length + "/" + batch.total + " assessed" : "",
        ].filter(Boolean).join(" · ");
      }
      await new Promise((resolve) => setTimeout(resolve, 500));
      batch = await api("compatibility-runs/" + encodeURIComponent(batch.id));
    }
    if (!batch.result) {
      if (panel?.isConnected) panel.textContent = batch.error || "The batch requires review.";
      playSound("execution", "review");
      toast(batch.error || "Compatibility batch requires review.", true);
      return null;
    }
    if (!panel?.isConnected) toast("Compatibility batch " + batch.state.replace("_", " ") + ".");
    return batch.result;
  } catch (error) {
    toast("Status unavailable. Stop remains available for this batch.", true);
    throw error;
  } finally {
    if (!["running", "cancelling"].includes(batch.state)) {
      state.activeCompatibilityId = "";
      $("#compat-stop-btn").hidden = true;
    }
  }
}

async function runScenario(overrideSelectedIds = null, exploratoryFingerprint = "") {
  if (!state.config?.preview && detectScenarioTargetMix().isMixed) {
    playSound("alerts", "warning");
    toast("Blocked: mixed physical and synthetic devices are not permitted in one workflow. Assign all actions to physical handsets or all to synthetic fixtures.", true);
    return;
  }
  const mode = state.runMode || "complete";
  const selectedIds = overrideSelectedIds || (mode === "selected" ? Array.from(state.selectedNodes) : []);
  if (mode === "selected") {
    if (!selectedIds.length) {
      toast("Select one or more boxes on the canvas to run.", true);
      return;
    }
    const sub = await api("scenarios/validate-subset", { scenario: state.scenario, selected_node_ids: selectedIds });
    if (!sub.valid) {
      $("#aux-dialog-title").textContent = "Selected action prerequisites";
      $("#aux-dialog-body").innerHTML = `
        <p>${esc(sub.message)}</p>
        <div class="ic-dialog-actions">
          <button type="button" id="run-include-prereqs-btn" data-expanded-ids="${esc(JSON.stringify(sub.expanded_node_ids || []))}" class="ic-pill ic-pill-run">Include prerequisites &amp; run</button>
        </div>
      `;
      $("#aux-dialog").showModal();
      return;
    }
  }

  const val = await api("scenarios/validate", { ...state.scenario, require_live_devices: !state.config.preview });
  state.lastValidation = val;
  state.nodeIssues = val.node_issues || {};
  state.nodeFixes = val.node_fixes || {};
  renderCanvas();
  if (!val.valid) {
    const issues = val.errors || [];
    const drift = issues.filter((item) => String(item.message || "").startsWith("Version drift on ") && item.fix?.kind === "repair_commission");
    if (val.logical_valid && drift.length === issues.length && drift.length > 0) {
      if (!exploratoryFingerprint) {
        playSound("alerts", "warning");
        showExploratoryExecutionDialog(val, overrideSelectedIds);
        return;
      }
    } else {
      playSound("alerts", "warning");
      showValidationDialog(val);
      return;
    }
  }
  if (state.config.preview) {
    toast("Logical checks passed. Preview mode disables live handset execution.", true);
    return;
  }
  if (mode === "step") {
    openStepRunConfirmDialog(exploratoryFingerprint);
    return;
  }

  const iterations = mode === "repeat" ? state.repeatIterations : 1;
  const grant = exploratoryFingerprint ? (await api("scenarios/exploratory-authorisation", {
    scenario: state.scenario, fingerprint: exploratoryFingerprint, mode, iterations,
    selected_node_ids: selectedIds, confirmed_physical_artifacts: true,
  })).grant : "";
  const srun = await api("scenarios/execute", {
    scenario: state.scenario,
    mode,
    iterations,
    selected_node_ids: selectedIds,
    confirmed_physical_artifacts: true,
    recording_session_id: state.recActiveId,
    exploratory_grant: grant,
  });
  if (srun.scenario_id) state.scenario.id = srun.scenario_id;
  if (srun.scenario_revision != null) state.scenario.revision = Number(srun.scenario_revision);
  markScenarioClean();
  state.activeRunId = srun.id;
  state.lastRunId = srun.id;
  state.activeRun = srun;
  state.bpActiveRep = {};
  closeExecNodePopover();
  $("#run-btn").hidden = true;
  $("#run-mode-btn").hidden = true;
  $("#logs-btn").hidden = false;
  renderCanvas();
  playSound("execution", "start");
  startRunPolling();
}

function applyLoadedScenario(scn) {
  state.scenario = scn;
  const hadInventoryState = state.selectedNodes.size > 0 || Boolean(state.nextCompat || state.bpNextCompat || state.compatibleOnly);
  state.selectedNodes.clear();
  state.selectedEdgeId = "";
  state.nodeIssues = {};
  state.nodeFixes = {};
  state.lastValidation = null;
  state.nextCompat = null;
  state.bpNextCompat = null;
  state.activeRun = null;
  state.activeRunId = "";
  state.lastRunId = "";
  state.activeTest = null;
  closeExecNodePopover();
  markScenarioClean();
  if (hadInventoryState) renderInventory();
  renderCanvas();
  void validateCurrentScenario(true);
}

function formatRunDateHuman(iso) {
  if (!iso) return "Unknown date";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return String(iso);
  const now = new Date();
  const sameDay = (a, b) => a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth() && a.getDate() === b.getDate();
  const yesterday = new Date(now);
  yesterday.setDate(now.getDate() - 1);
  const timeTxt = d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", hour12: false });
  if (sameDay(d, now)) return `Today, ${timeTxt}`;
  if (sameDay(d, yesterday)) return `Yesterday, ${timeTxt}`;
  const dateTxt = d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
  return `${dateTxt}, ${timeTxt}`;
}

function formatRunDateFull(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return String(iso);
  return d.toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric" });
}

async function refreshRunsSummaryBadge() {
  const badge = $("#runs-review-badge");
  if (!badge) return;
  try {
    const res = await api("scenario-runs?limit=1");
    const cnt = Number(res?.summary_counts?.needs_review || 0);
    badge.textContent = String(cnt);
    badge.hidden = cnt <= 0;
  } catch { /* ignore background badge refresh failure */ }
}

function formatRunsCardOutcome(item) {
  const oc = item.outcome_counts || {};
  const rc = item.review_counts || {};
  const st = String(item.state || "");
  if (st === "running" || st === "cancelling") {
    return { text: "Execution in progress", cls: "tone-returned" };
  }
  if (st === "cancelled") {
    const partial = (oc.passed || 0) + (oc.failed || 0) + (oc.inconclusive || 0);
    return {
      text: partial > 0 || item.has_partial_evidence ? "Cancelled · Partial results retained" : "Cancelled before completion",
      cls: "tone-cancelled",
    };
  }
  if (st === "paused") {
    return { text: "Paused · Step-through execution incomplete", cls: "tone-review" };
  }
  const parts = [];
  if (oc.passed) parts.push(`${oc.passed} returned`);
  if (oc.failed) parts.push(`${oc.failed} failed`);
  if (oc.inconclusive) parts.push(`${oc.inconclusive} uncertain`);
  const notRun = (oc.not_attempted || 0) + (oc.skipped || 0);
  if (notRun) parts.push(`${notRun} skipped`);
  if (rc.contradicted) parts.push(`${rc.contradicted} rejected`);
  if (item.outstanding_reviews) parts.push(`${item.outstanding_reviews} awaiting review`);
  if (rc.independently_verified) parts.push(`${rc.independently_verified} verified`);
  if (rc.confirmed) parts.push(`${rc.confirmed} confirmed`);

  let cls = "tone-returned";
  if (item.verification_status === "rejected" || rc.contradicted > 0 || item.verification_status === "failed" || st === "failed") {
    cls = "tone-failed";
  } else if (item.outstanding_reviews > 0 || item.verification_status === "needs_review") {
    cls = oc.passed && !oc.failed && !oc.inconclusive ? "tone-returned" : "tone-review";
  } else if (item.verification_status === "verified_passed") {
    cls = "tone-verified";
  } else if (item.verification_status === "confirmed_passed") {
    cls = "tone-confirmed";
  }
  return { text: parts.join(" · ") || item.summary || "Recorded execution", cls };
}

function duplicateRunScenario(srunId, onCancel = null) {
  confirmUnsavedScenarioChanges(async () => {
    try {
      const dup = await api(`scenario-runs/${encodeURIComponent(srunId)}/duplicate-scenario`, {});
      state.savedScenarios = await api("scenarios");
      $("#export-run-dialog")?.close();
      $("#aux-dialog")?.close();
      applyLoadedScenario(dup);
      toast(`Duplicated '${dup.name}' from historical revision r${dup.source_scenario_revision}.`);
    } catch (err) {
      toast(err.message, true);
    }
  }, onCancel);
}

function parseContentDispositionFilename(headerVal, fallbackName) {
  const m = /filename="([^"]+)"/i.exec(String(headerVal || ""));
  return m ? m[1] : fallbackName;
}

function openRunExportModal(runMeta) {
  const dlg = $("#export-run-dialog");
  const sub = $("#export-dialog-sub");
  const body = $("#export-dialog-body");
  if (!dlg || !body || !runMeta?.id) return;
  const scnName = runMeta.scenario_name || "Scenario execution";
  const dateTxt = formatRunDateFull(runMeta.started_at) || formatRunDateHuman(runMeta.started_at);
  const isSyn = Boolean(
    runMeta.is_synthetic_simulation
    || runMeta.execution_channel === "synthetic"
    || runMeta.fitness?.is_synthetic_simulation
  );
  if (sub) {
    sub.innerHTML = `<span>${esc(scnName)}${dateTxt ? ` · ${esc(dateTxt)}` : ""}</span>`
      + (isSyn ? `<span class="ic-sim-chip">Synthetic</span>` : "");
  }

  const options = [
    {
      key: "csv", title: "CSV", desc: "Tabular activity records", checked: false,
      ico: `<svg width="16" height="16" viewBox="0 0 16 16" fill="none"><rect x="2.5" y="2.5" width="11" height="11" rx="1.5" stroke="currentColor" stroke-width="1.3"/><path d="M2.5 6.5h11M6.5 6.5v7" stroke="currentColor" stroke-width="1.3"/></svg>`,
    },
    {
      key: "xlsx", title: "Excel workbook", desc: "Activities, timings, reviews and evidence index", checked: true,
      ico: `<svg width="16" height="16" viewBox="0 0 16 16" fill="none"><rect x="2.5" y="2.5" width="11" height="11" rx="1.5" stroke="currentColor" stroke-width="1.3"/><path d="M2.5 6h11M2.5 9.5h11M6.5 2.5v11" stroke="currentColor" stroke-width="1.3"/></svg>`,
    },
    {
      key: "jsonl", title: "JSONL", desc: "Machine readable activity records", checked: false,
      ico: `<svg width="16" height="16" viewBox="0 0 16 16" fill="none"><path d="M5 2.5h4.5L13 6v7.5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1v-10a1 1 0 0 1 1-1Z" stroke="currentColor" stroke-width="1.3"/><path d="M6.5 9l-1 1 1 1M9.5 9l1 1-1 1" stroke="currentColor" stroke-width="1.2" stroke-linecap="round"/></svg>`,
    },
    {
      key: "manifest", title: "Execution manifest", desc: "Configuration, provenance and outcomes", checked: true,
      ico: `<svg width="16" height="16" viewBox="0 0 16 16" fill="none"><path d="M6.2 9.8 9.8 6.2M5 11.2a2.4 2.4 0 0 1 0-3.4l1.1-1.1a2.4 2.4 0 0 1 3.4 0M11 4.8a2.4 2.4 0 0 1 0 3.4L9.9 9.3a2.4 2.4 0 0 1-3.4 0" stroke="currentColor" stroke-width="1.3" stroke-linecap="round"/></svg>`,
    },
    {
      key: "package", title: "Complete evidence package", desc: "Recorded artefacts and SHA-256 integrity manifest", checked: true,
      ico: `<svg width="16" height="16" viewBox="0 0 16 16" fill="none"><rect x="2.5" y="3.5" width="11" height="9" rx="1.5" stroke="currentColor" stroke-width="1.3"/><path d="M2.5 6.5h11M6.5 9h3" stroke="currentColor" stroke-width="1.3" stroke-linecap="round"/></svg>`,
    },
  ];

  body.innerHTML = `
    <div class="ic-export-opts">
      ${options.map((o) => `
        <label class="ic-export-opt">
          <input type="checkbox" class="ic-export-fmt-cb" value="${esc(o.key)}"${o.checked ? " checked" : ""}>
          <span class="ic-export-opt-ico" aria-hidden="true">${o.ico}</span>
          <span>
            <div class="ic-export-opt-title">${esc(o.title)}</div>
            <div class="ic-export-opt-desc">${esc(o.desc)}</div>
          </span>
        </label>
      `).join("")}
    </div>
    <div class="ic-export-scope-note">
      <svg width="14" height="14" viewBox="0 0 16 16" fill="none" style="flex-shrink:0;margin-top:2px;" aria-hidden="true">
        <path d="M8 2.5a5.5 5.5 0 1 0 5.5 5.5A5.5 5.5 0 0 0 8 2.5Zm0 3v3l2 1.2" stroke="currentColor" stroke-width="1.3" stroke-linecap="round"/>
      </svg>
      <span>Only the selected execution will be included. Original records remain unchanged.${isSyn ? " Synthetic simulation provenance is preserved throughout." : ""}</span>
    </div>
    <div id="export-run-error" class="ic-form-error" role="alert" hidden></div>
    <button type="button" id="export-run-submit-btn" class="ic-pill ic-btn-primary-dark ic-export-submit">Export 3 selected formats</button>
  `;

  const clearExportErr = () => {
    const errEl = $("#export-run-error", body);
    if (errEl) {
      errEl.textContent = "";
      errEl.hidden = true;
    }
  };
  const syncCount = () => {
    const checked = $$(".ic-export-fmt-cb:checked", body);
    const btn = $("#export-run-submit-btn", body);
    if (!btn) return;
    btn.disabled = checked.length === 0;
    btn.textContent = checked.length === 0
      ? "Select at least one format"
      : (checked.length === 1 ? "Export 1 selected format" : `Export ${checked.length} selected formats`);
  };
  for (const cb of $$(".ic-export-fmt-cb", body)) {
    cb.addEventListener("change", () => {
      clearExportErr();
      syncCount();
    });
  }
  syncCount();

  $("#export-run-submit-btn", body).onclick = async () => {
    const formats = $$(".ic-export-fmt-cb:checked", body).map((cb) => cb.value);
    if (!formats.length) return;
    clearExportErr();
    const btn = $("#export-run-submit-btn", body);
    btn.disabled = true;
    btn.textContent = "Preparing export…";
    try {
      const resp = await fetch(`/api/scenario-runs/${encodeURIComponent(runMeta.id)}/export`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-PUMA-Token": state.config.token || "",
        },
        body: JSON.stringify({ formats }),
      });
      if (!resp.ok) {
        const errPayload = await resp.json().catch(() => ({}));
        throw new Error(errPayload.error || `Export failed (${resp.status})`);
      }
      const blob = await resp.blob();
      const fallback = formats.length === 1 ? `puma-execution.${formats[0] === "manifest" ? "json" : (formats[0] === "package" ? "zip" : formats[0])}` : "puma-execution-export-bundle.zip";
      const fname = parseContentDispositionFilename(resp.headers.get("Content-Disposition"), fallback);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = fname;
      document.body.append(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1500);
      dlg.close();
      toast(`Exported ${fname}.`);
    } catch (err) {
      const errEl = $("#export-run-error", body);
      if (errEl) {
        errEl.textContent = err.message || "Export failed.";
        errEl.hidden = false;
      }
      syncCount();
    }
  };

  if (!dlg.open) dlg.showModal();
}

async function openRunsHistoryModal() {
  const dlg = $("#aux-dialog");
  const body = $("#aux-dialog-body");
  if (!dlg || !body) return;
  dlg.classList.remove("ic-dialog-wide-exec");
  dlg.classList.add("ic-dialog-wide-runs");
  body.dataset.runInspector = "";
  $("#aux-dialog-title").textContent = "Execution history";

  if (!state.runsFilterState) {
    state.runsFilterState = { q: "", status: "", channel: "" };
  }
  const fState = state.runsFilterState;

  body.innerHTML = `
    <div class="ic-runs-shell">
      <div class="ic-runs-subhead">Research workspace · All scenarios</div>
      <div class="ic-runs-toolbar">
        <div class="ic-runs-search-wrap">
          <svg class="ic-runs-search-ico" width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true">
            <circle cx="7" cy="7" r="4.5" stroke="currentColor" stroke-width="1.4"/><path d="M10.5 10.5 13.5 13.5" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/>
          </svg>
          <input id="runs-search-input" class="ic-runs-search-input" type="search" value="${esc(fState.q)}" placeholder="Find an execution…" aria-label="Find an execution">
        </div>
        <select id="runs-channel-filter" class="ic-runs-channel-select" aria-label="Filter by source">
          <option value=""${!fState.channel ? " selected" : ""}>All sources</option>
          <option value="physical"${fState.channel === "physical" ? " selected" : ""}>Physical handsets</option>
          <option value="synthetic"${fState.channel === "synthetic" ? " selected" : ""}>Synthetic simulations</option>
        </select>
      </div>
      <div id="runs-filter-bar" class="ic-runs-filters" role="group" aria-label="Execution status filters"></div>
      <div id="runs-list-host" class="ic-runs-list"><div class="ic-muted">Loading execution history…</div></div>
    </div>
  `;
  if (!dlg.open) dlg.showModal();

  let reqToken = 0;
  const loadList = async () => {
    const myTok = ++reqToken;
    const qs = new URLSearchParams();
    if (fState.q) qs.set("q", fState.q);
    if (fState.status) qs.set("status", fState.status);
    if (fState.channel) qs.set("channel", fState.channel);
    let data;
    try {
      data = await api(`scenario-runs?${qs.toString()}`);
    } catch (err) {
      if (myTok !== reqToken) return;
      $("#runs-list-host", body).innerHTML = `<div class="ic-muted">${esc(err.message)}</div>`;
      return;
    }
    if (myTok !== reqToken) return;

    const counts = data.summary_counts || {};
    const revBadge = $("#runs-review-badge");
    if (revBadge) {
      const nr = Number(counts.needs_review || 0);
      revBadge.textContent = String(nr);
      revBadge.hidden = nr <= 0;
    }

    const pills = [
      { key: "", label: "All", cnt: counts.all || 0 },
      { key: "needs_review", label: "Needs review", cnt: counts.needs_review || 0 },
      { key: "confirmed", label: "Confirmed", cnt: counts.confirmed || 0 },
      { key: "failed", label: "Failed", cnt: counts.failed || 0 },
      { key: "cancelled", label: "Cancelled", cnt: counts.cancelled || 0 },
      { key: "incomplete", label: "Incomplete", cnt: counts.incomplete || 0 },
    ];
    const filterBar = $("#runs-filter-bar", body);
    filterBar.innerHTML = pills.map((p) => `
      <button type="button" class="ic-runs-filter-pill${fState.status === p.key ? " is-active" : ""}" data-runs-filter="${esc(p.key)}" aria-pressed="${fState.status === p.key ? "true" : "false"}">
        <span>${esc(p.label)}</span>
        <span class="ic-runs-filter-cnt">${p.cnt}</span>
      </button>
    `).join("");
    for (const pb of $$("[data-runs-filter]", filterBar)) {
      pb.addEventListener("click", () => {
        fState.status = pb.dataset.runsFilter || "";
        void loadList();
      });
    }

    const listHost = $("#runs-list-host", body);
    const items = data.items || [];
    if (!items.length) {
      listHost.innerHTML = `<div class="ic-muted" style="padding:18px 8px;text-align:center;">${
        data.total === 0
          ? "No scenario executions recorded yet. Run a scenario to preserve history and artefacts here."
          : "No executions match the selected search and filters."
      }</div>`;
      return;
    }

    listHost.replaceChildren();
    for (const item of items) {
      const card = document.createElement("article");
      const hasRev = item.outstanding_reviews > 0;
      card.className = `ic-runs-card${hasRev ? " is-needs-review" : ""}`;
      card.dataset.runCardId = item.id;

      const dotCls = ["running", "cancelling"].includes(item.state) ? "ic-run-dot-running"
        : (item.verification_status === "rejected" || item.state === "failed" || (item.outcome_counts?.failed || 0) > 0) ? "ic-run-dot-failed"
        : item.state === "cancelled" ? "ic-run-dot-cancelled"
        : item.verification_status === "verified_passed" ? "ic-run-dot-verified"
        : item.verification_status === "confirmed_passed" ? "ic-run-dot-passed"
        : item.state === "completed" ? "ic-run-dot-returned"
        : "ic-run-dot-review";

      const tags = [];
      if (item.scenario_deleted) tags.push(`<span class="ic-runs-tag ic-runs-tag-del">Scenario deleted</span>`);
      else if (item.scenario_modified) tags.push(`<span class="ic-runs-tag ic-runs-tag-warn">Edited since run · r${esc(item.scenario_revision)}</span>`);
      if (item.is_synthetic_simulation) tags.push(`<span class="ic-runs-tag ic-runs-tag-syn">Synthetic</span>`);

      const metaParts = [
        formatRunDateHuman(item.started_at),
        (item.devices || []).join(", ") || "No device recorded",
        item.execution_mode && item.execution_mode !== "complete" ? `${item.execution_mode} mode` : "",
      ].filter(Boolean);

      const outcome = formatRunsCardOutcome(item);
      card.innerHTML = `
        <div class="ic-runs-card-top">
          <div class="ic-runs-card-title-row">
            <span class="ic-run-dot ${dotCls}" aria-hidden="true"></span>
            <span class="ic-runs-card-title">${esc(item.scenario_name || "Untitled scenario")}</span>
          </div>
          ${tags.length ? `<div class="ic-runs-card-badges">${tags.join("")}</div>` : ""}
        </div>
        <div class="ic-runs-card-meta">${esc(metaParts.join(" · "))}</div>
        <div class="ic-runs-card-outcome ${outcome.cls}">${esc(outcome.text)}</div>
        <div class="ic-runs-card-actions">
          <button type="button" class="ic-btn-xs ic-btn-primary-dark" data-run-inspect="${esc(item.id)}">Inspect</button>
          <button type="button" class="ic-btn-xs" data-run-export="${esc(item.id)}">Export</button>
          <button type="button" class="ic-btn-xs" data-run-duplicate="${esc(item.id)}"${item.scenario_revision_available ? "" : " disabled title=\"Historical revision snapshot unavailable\""}>Duplicate scenario</button>
        </div>
      `;

      $("[data-run-inspect]", card).addEventListener("click", async () => {
        try {
          const fullRun = await api(`scenario-runs/${encodeURIComponent(item.id)}`);
          const scnHist = item.scenario_id ? await api(`scenarios/${encodeURIComponent(item.scenario_id)}/runs`).catch(() => []) : [];
          openExecutionInspector(fullRun, scnHist, null, { fromRunsHistory: true });
        } catch (err) {
          toast(err.message, true);
        }
      });
      $("[data-run-export]", card).addEventListener("click", () => {
        openRunExportModal(item);
      });
      $("[data-run-duplicate]", card).addEventListener("click", () => {
        duplicateRunScenario(item.id, () => void openRunsHistoryModal());
      });

      listHost.append(card);
    }
  };

  let searchTimer = null;
  $("#runs-search-input", body)?.addEventListener("input", (e) => {
    fState.q = e.target.value || "";
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => void loadList(), 120);
  });
  $("#runs-channel-filter", body)?.addEventListener("change", (e) => {
    fState.channel = e.target.value || "";
    void loadList();
  });

  await loadList();
}

async function openRunHistory() {
  try {
    const scenarioId = state.scenario.id || state.activeRun?.scenario_id;
    const history = scenarioId ? await api("scenarios/" + encodeURIComponent(scenarioId) + "/runs") : [];
    const matchingRun = state.activeRun?.scenario_id === scenarioId ? state.activeRun : null;
    const targetId = matchingRun?.id || history[0]?.id || state.lastRunId || state.activeRunId;
    const run = targetId ? await api("scenario-runs/" + encodeURIComponent(targetId)) : null;
    if (run && state.activeRun?.id === run.id) state.activeRun = run;
    openExecutionInspector(run, history);
  } catch (err) {
    toast(err.message, true);
  }
}

function renderIntendedActivityCard(node, run) {
  const ia = node?.intended_activity;
  const card = document.createElement("div");
  card.className = "ic-insp-card ic-insp-intended-card";
  card.dataset.intendedAvailable = ia?.available ? "true" : "false";

  const lbl = document.createElement("div");
  lbl.className = "ic-insp-section-lbl";
  lbl.textContent = "Intended activity";
  card.append(lbl);

  if (ia?.available && ia.summary) {
    const main = document.createElement("div");
    main.className = "ic-insp-intended-main";
    main.textContent = ia.summary;
    card.append(main);

    const rev = ia.scenario_revision ?? run?.scenario_revision;
    const metaParts = [
      rev != null ? `Inherited from executed scenario revision r${rev}` : "Inherited from executed scenario revision",
      ia.blueprint_name ? `Blueprint: ${ia.blueprint_name}${ia.blueprint_revision != null ? ` (r${ia.blueprint_revision})` : ""}` : "",
      ia.account_display ? `Account: ${ia.account_display}` : "",
      ia.recipient ? `Recipient: ${ia.recipient}` : "",
    ].filter(Boolean);
    const metaEl = document.createElement("div");
    metaEl.className = "ic-insp-intended-meta";
    metaEl.textContent = metaParts.join(" · ");
    card.append(metaEl);

    if (Array.isArray(ia.parameter_resolutions) && ia.parameter_resolutions.length) {
      const resBox = document.createElement("div");
      resBox.className = "ic-insp-intended-resolutions";
      for (const pr of ia.parameter_resolutions) {
        const row = document.createElement("div");
        row.className = "ic-insp-intended-res-row";
        const kindTag = pr.source === "blueprint_parameter"
          ? "Blueprint parameter"
          : (pr.source === "magic_variable" ? "Magic variable" : "Resolved parameter");
        row.innerHTML =
          `<span class="ic-insp-intended-res-lbl">${esc(pr.label || pr.field)} (${esc(kindTag)}):</span> ` +
          `<span class="ic-muted">Planned</span> <code>${esc(pr.planned)}</code> ` +
          `<span class="ic-muted">→ Resolved</span> <code>${esc(pr.resolved)}</code>`;
        resBox.append(row);
      }
      card.append(resBox);
    }
  } else {
    const unavail = document.createElement("div");
    unavail.className = "ic-muted";
    unavail.style.fontSize = "12.5px";
    unavail.textContent = ia?.unavailable_reason || "Intended activity details are unavailable for this historical execution.";
    card.append(unavail);
  }
  return card;
}

function openExecutionInspector(run, history = [], selectedNodeId = null, opts = {}) {
  const dlg = $("#aux-dialog");
  const body = $("#aux-dialog-body");
  const prevSameRun = body.dataset.runInspector === (run?.id || "");
  if (!prevSameRun) state.inspBatchChecked = new Set();
  body.dataset.runInspector = run?.id || "";
  body._runHistory = history;
  body._inspOpts = opts || {};
  $("#aux-dialog-title").textContent = "Execution inspector";
  dlg?.classList.remove("ic-dialog-wide-runs");
  dlg?.classList.add("ic-dialog-wide-exec");
  const status = {
    pending: "Planned", running: "In progress", passed: "Completed",
    failed: "Failed", inconclusive: "Needs review", skipped: "Skipped", cancelled: "Cancelled",
  };
  if (!run) {
    dlg?.classList.remove("ic-dialog-wide-exec");
    body.textContent = "No saved executions for this scenario.";
    if (!dlg.open) dlg.showModal();
    return;
  }

  const nodes = run.nodes || {};
  const order = Array.from(new Set([...(run.ordered_node_ids || []), ...Object.keys(nodes)])).filter((id) => Boolean(nodes[id]));
  if (selectedNodeId && nodes[selectedNodeId]) {
    state.inspSelectedNodeId = selectedNodeId;
    state.inspViewLogs = false;
  } else if (!prevSameRun || (!state.inspSelectedNodeId && order.length) || (state.inspSelectedNodeId && !nodes[state.inspSelectedNodeId])) {
    state.inspSelectedNodeId = order[0] || "";
    state.inspViewLogs = false;
  }

  const shell = document.createElement("div");
  shell.className = "ic-insp-shell";

  // Top Header Bar
  const head = document.createElement("div");
  head.className = "ic-insp-head";
  const headLeft = document.createElement("div");
  headLeft.className = "ic-insp-head-left";

  const titleRow = document.createElement("div");
  titleRow.className = "ic-insp-head-title";
  const isRunning = ["running", "cancelling"].includes(run.state);
  const inspRejCnt = Number(run.review_counts?.contradicted || 0);
  let cInspVer = 0;
  let cInspConf = 0;
  let cInspRej = 0;
  for (const nid of order) {
    const bk = deriveExecNodeBadge(nodes[nid]).key;
    if (bk === "verified") cInspVer += 1;
    else if (bk === "confirmed") cInspConf += 1;
    else if (bk === "rejected") cInspRej += 1;
  }
  const inspHasRejected = !isRunning && (run.review_status === "contradicted" || inspRejCnt > 0 || cInspRej > 0);
  const inspAllVerified = !isRunning && run.state === "completed" && !inspHasRejected && order.length > 0 && cInspVer === order.length;
  const inspAllConfirmed = !isRunning && run.state === "completed" && !inspHasRejected && order.length > 0 && (cInspVer + cInspConf) === order.length;
  const dotCls = isRunning ? "ic-run-dot-running"
    : (run.state === "failed" || inspHasRejected) ? "ic-run-dot-failed"
    : run.state === "cancelled" ? "ic-run-dot-cancelled"
    : inspAllVerified ? "ic-run-dot-verified"
    : inspAllConfirmed ? "ic-run-dot-passed"
    : run.state === "completed" ? "ic-run-dot-returned"
    : "ic-run-dot-review";
  const dot = document.createElement("span");
  dot.className = `ic-run-dot ${dotCls}`;
  titleRow.append(dot);
  const mainTitle = document.createElement("span");
  const cRunnerReturned = order.filter((nid) => nodes[nid]?.state === "passed").length;
  mainTitle.textContent = (inspHasRejected && run.state !== "failed")
    ? `${order.length} step(s) — runner returned cleanly (${cRunnerReturned}/${order.length}) · Review: ${run.review_summary || "Review rejected"}`
    : (run.summary || status[run.state] || "Execution in progress");
  titleRow.append(mainTitle);
  if (run.is_synthetic_simulation || run.execution_channel === "synthetic" || run.fitness?.is_synthetic_simulation) {
    const simPill = document.createElement("span");
    simPill.className = "ic-sim-chip";
    simPill.textContent = "Synthetic simulation";
    titleRow.append(simPill);
  }
  headLeft.append(titleRow);

  const elapsedTxt = computeRunElapsedText(run);
  const devTxt = runDeviceAliasesText(run);
  const subRow = document.createElement("div");
  subRow.className = "ic-insp-head-sub";
  const subParts = [
    run.scenario_name ? `Scenario: ${run.scenario_name} (r${run.scenario_revision ?? 1})` : "",
    elapsedTxt ? `Duration: ${elapsedTxt}` : "",
    devTxt ? `Devices: ${devTxt}` : "",
    `${order.length} step${order.length === 1 ? "" : "s"}`,
  ].filter(Boolean);
  subRow.textContent = subParts.join(" · ");
  headLeft.append(subRow);
  head.append(headLeft);

  const headRight = document.createElement("div");
  headRight.className = "ic-insp-head-right";

  if (opts?.fromRunsHistory) {
    const backRunsBtn = document.createElement("button");
    backRunsBtn.type = "button";
    backRunsBtn.id = "exec-back-runs-btn";
    backRunsBtn.className = "ic-btn-xs";
    backRunsBtn.textContent = "← Runs";
    backRunsBtn.addEventListener("click", () => void openRunsHistoryModal());
    headRight.append(backRunsBtn);
  }

  // Mutually exclusive summary counts
  let cVer = 0; let cConf = 0; let cRet = 0; let cRev = 0; let cRej = 0; let cFail = 0; let cSkip = 0;
  for (const nid of order) {
    const b = deriveExecNodeBadge(nodes[nid]);
    if (b.key === "verified") cVer += 1;
    else if (b.key === "confirmed") cConf += 1;
    else if (b.key === "returned" || b.key === "passed") cRet += 1;
    else if (b.key === "needs_review" || b.key === "inconclusive") cRev += 1;
    else if (b.key === "rejected") cRej += 1;
    else if (b.key === "failed") cFail += 1;
    else if (b.key === "skipped" || b.key === "cancelled") cSkip += 1;
  }
  const countsWrap = document.createElement("div");
  countsWrap.className = "ic-run-counts";
  if (cVer) countsWrap.innerHTML += `<span class="ic-run-cnt ic-run-cnt-verified">${cVer} verified</span> `;
  if (cConf) countsWrap.innerHTML += `<span class="ic-run-cnt ic-run-cnt-confirmed">${cConf} confirmed</span> `;
  if (cRet) countsWrap.innerHTML += `<span class="ic-run-cnt ic-run-cnt-returned">${cRet} returned</span> `;
  if (cRev) countsWrap.innerHTML += `<span class="ic-run-cnt ic-run-cnt-review">${cRev} review</span> `;
  if (cRej) countsWrap.innerHTML += `<span class="ic-run-cnt ic-run-cnt-rejected">${cRej} rejected</span> `;
  if (cFail) countsWrap.innerHTML += `<span class="ic-run-cnt ic-run-cnt-failed">${cFail} failed</span> `;
  if (cSkip) countsWrap.innerHTML += `<span class="ic-run-cnt ic-run-cnt-skipped">${cSkip} skipped</span>`;
  if (countsWrap.childNodes.length) headRight.append(countsWrap);

  if (history.length > 1) {
    const picker = document.createElement("select");
    picker.className = "ic-insp-history-select";
    picker.setAttribute("aria-label", "Execution history");
    for (const entry of history) {
      const date = new Date(entry.started_at).toLocaleString();
      picker.add(new Option(`${date} · ${String(entry.state || "").replaceAll("_", " ")}`, entry.id));
    }
    picker.value = run.id;
    picker.addEventListener("change", async () => {
      try {
        openExecutionInspector(await api(`scenario-runs/${encodeURIComponent(picker.value)}`), history, null, body._inspOpts || opts || {});
      } catch (err) { toast(err.message, true); }
    });
    headRight.append(picker);
  }

  const dupScnBtn = document.createElement("button");
  dupScnBtn.type = "button";
  dupScnBtn.id = "exec-duplicate-scn-btn";
  dupScnBtn.className = "ic-btn-xs";
  dupScnBtn.textContent = "Duplicate scenario";
  dupScnBtn.title = "Create a new editable experiment from this execution's preserved scenario revision";
  if (run.scenario_revision_available === false) {
    dupScnBtn.disabled = true;
    dupScnBtn.title = "Historical scenario revision snapshot is unavailable";
  }
  dupScnBtn.addEventListener("click", () => duplicateRunScenario(run.id, () => openExecutionInspector(run, history, selectedNodeId, opts)));
  headRight.append(dupScnBtn);

  const exportBtn = document.createElement("button");
  exportBtn.type = "button";
  exportBtn.id = "exec-export-run-btn";
  exportBtn.className = "ic-btn-xs";
  exportBtn.textContent = "Export";
  exportBtn.title = "Export CSV, Excel workbook, JSONL, execution manifest, or complete ZIP evidence package";
  exportBtn.addEventListener("click", () => {
    openRunExportModal(run);
  });
  headRight.append(exportBtn);
  head.append(headRight);
  shell.append(head);

  const curDraftRev = state.scenario.revision ?? run.scenario_current_revision ?? run.scenario_revision;
  const differentScenario = Boolean(run.scenario_id && (!state.scenario.id || run.scenario_id !== state.scenario.id));
  if (run.scenario_deleted) {
    const revBanner = document.createElement("div");
    revBanner.className = "ic-exec-rev-banner ic-insp-rev-strip ic-insp-deleted-banner";
    revBanner.textContent = `Historical execution from a deleted scenario (revision r${run.scenario_revision ?? 1}) — read-only record.`;
    shell.append(revBanner);
  } else if (differentScenario) {
    const revBanner = document.createElement("div");
    revBanner.className = "ic-exec-rev-banner ic-insp-rev-strip";
    revBanner.textContent = `Historical execution from '${run.scenario_name || "saved scenario"}' (revision r${run.scenario_revision ?? 1}) — read-only record.`;
    shell.append(revBanner);
  } else if (isRunHistoricalAgainstCanvas(run)) {
    const revBanner = document.createElement("div");
    revBanner.className = "ic-exec-rev-banner ic-insp-rev-strip";
    revBanner.textContent = Number(curDraftRev) === 0
      ? `Previous run from saved revision r${run.scenario_revision ?? 1} (canvas currently holds an unsaved draft).`
      : `Previous run (revision r${run.scenario_revision ?? 1} vs current canvas ${isScenarioDirty() && Number(run.scenario_revision) === Number(curDraftRev) ? "edited draft" : `revision r${curDraftRev}`}) — reflects an earlier graph revision.`;
    shell.append(revBanner);
  }

  // Master-detail body
  const split = document.createElement("div");
  split.className = "ic-insp-split";

  const rail = document.createElement("aside");
  rail.className = "ic-insp-rail";
  rail.setAttribute("aria-label", "Execution steps");
  const railScroll = document.createElement("div");
  railScroll.className = "ic-insp-rail-scroll";

  const detail = document.createElement("section");
  detail.className = "ic-insp-detail";
  detail.setAttribute("aria-label", "Step details");

  const renderRightStep = (nodeId) => {
    const node = nodes[nodeId];
    if (!node) return;
    const meta = run.node_meta?.[nodeId] || {};
    const diag = node.diagnostic_summary || {};
    const legacyDiag = run.fitness?.node_diagnostics?.[node.node_id] || {};
    const badge = deriveExecNodeBadge(node);
    const toneCls = execToneClassForBadge(badge.key);
    const appId = diag.app_id || meta.app_id || "";
    const appName = state.apps[appId]?.name || diag.app_name || appId || "";
    const headline = diag.headline || legacyDiag.reconciliation_reason || node.outcome ||
      (node.state === "failed" ? "The runner reported a failure." : "Waiting for the runner.");

    const details = document.createElement("details");
    details.className = "ic-execution-step ic-insp-step-pane";
    details.open = true;

    const summary = document.createElement("summary");
    summary.addEventListener("click", (ev) => ev.preventDefault());
    const paneHead = document.createElement("div");
    paneHead.className = "ic-insp-pane-head";

    const titleBox = document.createElement("div");
    titleBox.className = "ic-insp-pane-title";
    if (appId) {
      const logoSpan = document.createElement("span");
      logoSpan.innerHTML = appLogo(appId, 18);
      titleBox.append(logoSpan);
    }
    const h3 = document.createElement("h3");
    h3.textContent = humanNodeLabelFromRun(run, nodeId);
    titleBox.append(h3);
    if (appName) {
      const appTag = document.createElement("span");
      appTag.className = "ic-muted";
      appTag.style.fontSize = "12px";
      appTag.textContent = appName;
      titleBox.append(appTag);
    }
    const pillSpan = document.createElement("span");
    pillSpan.className = `ic-node-status ${badge.pillCls}`;
    pillSpan.style.marginTop = "0";
    pillSpan.textContent = badge.label + (badge.durationText ? ` · ${badge.durationText}` : "");
    titleBox.append(pillSpan);
    paneHead.append(titleBox);

    const metaBits = [
      diag.activity_started_text,
      diag.execution_stage_label || diag.execution_stage ? `Stage: ${diag.execution_stage_label || diag.execution_stage}` : "",
      diag.version_drift ? `Version drift: installed ${diag.installed_version || "?"} (supported ${diag.supported_version || "?"})` : "",
    ].filter(Boolean);
    const copyBtn = document.createElement("button");
    copyBtn.type = "button";
    copyBtn.className = "ic-btn-xs ic-copy-diag-btn";
    copyBtn.textContent = "Copy summary";
    copyBtn.title = "Copy concise diagnostic summary without raw traceback";
    const stepConciseText = buildConciseDiagnosticText({
      actionLabel: humanNodeLabelFromRun(run, nodeId),
      appName,
      statusLabel: badge.label,
      execStatusLabel: badge.label,
      reviewSummary: derivePractitionerReviewSummary(node),
      durationText: badge.durationText,
      headline,
      activityStartedText: diag.activity_started_text || "",
      metaBits,
      knownIssue: diag.known_compatibility_issue?.corroborated_by_hierarchy ? diag.known_compatibility_issue : null,
      guidance: diag.recovery_guidance,
      timing: node.timing,
      legacyDiag,
      errorSummary: node.error || diag.technical?.appium_error || legacyDiag.appium_error || "",
      isSynthetic: Boolean(run?.is_synthetic_simulation || run?.execution_channel === "synthetic" || node?.is_synthetic_simulation),
      intendedActivity: node.intended_activity || null,
    });
    copyBtn.dataset.diagSummary = stepConciseText;
    copyBtn.addEventListener("click", (ev) => {
      ev.stopPropagation();
      copyDiagnosticSummary(stepConciseText, copyBtn);
    });
    paneHead.append(copyBtn);
    summary.append(paneHead);
    details.append(summary);

    // 0. Intended activity card (above execution outcome and captured evidence)
    details.append(renderIntendedActivityCard(node, run));

    // 1. Outcome & diagnostics hero card
    const heroCard = document.createElement("div");
    heroCard.className = `ic-insp-card ic-insp-card-hero ${toneCls}`;
    const expP = document.createElement("p");
    expP.className = "ic-exec-headline";
    expP.innerHTML = `<strong>${esc(headline)}</strong>`;
    heroCard.append(expP);
    if (metaBits.length) {
      const metaRow = document.createElement("div");
      metaRow.className = "ic-exec-meta-pills";
      metaRow.style.marginTop = "7px";
      for (const txt of metaBits) {
        const tag = document.createElement("span");
        tag.className = "ic-exec-meta-tag";
        tag.textContent = txt;
        metaRow.append(tag);
      }
      heroCard.append(metaRow);
    }
    const knownIssue = diag.known_compatibility_issue?.corroborated_by_hierarchy ? diag.known_compatibility_issue : null;
    if (knownIssue) {
      const kiBox = document.createElement("div");
      kiBox.className = "ic-exec-known-issue";
      kiBox.style.marginTop = "8px";
      kiBox.innerHTML = `<strong>${esc(knownIssue.title || "Matches known compatibility issue")} (${esc(knownIssue.id)})</strong><div>${esc(knownIssue.summary)}</div><div class="ic-muted" style="margin-top:2px;color:#78350f;">${esc(knownIssue.detail)}</div>`;
      heroCard.append(kiBox);
    }
    details.append(heroCard);

    // 2. Evidence card
    const evItems = collectNodeEvidence(node, diag, legacyDiag);
    const evCard = document.createElement("div");
    evCard.className = "ic-insp-card";
    const evLbl = document.createElement("div");
    evLbl.className = "ic-insp-section-lbl";
    evLbl.textContent = "Captured evidence";
    evCard.append(evLbl);
    if (evItems.length) {
      const scopeId = `insp-${nodeId.replace(/[^a-zA-Z0-9_-]/g, "_")}`;
      const evWrap = document.createElement("div");
      evWrap.innerHTML = renderEvidenceBarHtml(evItems, scopeId);
      for (const btn of $$("[data-exec-preview]", evWrap)) {
        btn.addEventListener("click", () => {
          const ev = evItems[Number(btn.dataset.evIdx)];
          void showEvidencePreview($(`#exec-preview-${CSS.escape(scopeId)}`, evWrap), ev);
        });
      }
      evCard.append(evWrap);
    } else {
      const noEv = document.createElement("div");
      noEv.className = "ic-muted";
      noEv.style.fontSize = "12px";
      noEv.textContent = "No screenshot, UI hierarchy, or GTL artefact recorded for this step.";
      evCard.append(noEv);
    }
    if (Array.isArray(node.native_artifacts) && node.native_artifacts.length) {
      const dlList = document.createElement("div");
      dlList.className = "ic-insp-artefacts-list";
      for (const art of node.native_artifacts) {
        const dlHref = safeArtifactDownloadUrl(art?.download_url);
        if (!dlHref) continue;
        const link = document.createElement("a");
        link.className = "ic-insp-artefact-link";
        link.href = dlHref;
        link.setAttribute("download", art.name || "artefact");
        link.textContent = `Download ${art.name || art.kind || "artefact"}`;
        dlList.append(link);
      }
      if (dlList.childNodes.length) evCard.append(dlList);
    }
    details.append(evCard);

    // 3. Practitioner confirmation card (when available)
    if (node.review) {
      if (node.review.available) {
        const revWrap = document.createElement("div");
        revWrap.style.marginBottom = "11px";
        revWrap.innerHTML = `<div class="ic-insp-section-lbl">Practitioner observation &amp; verification</div>${renderStepReviewFormHtml(node.review, "exec-insp")}`;
        const inspForm = $("#exec-insp-review-form", revWrap);
        inspForm?.addEventListener("submit", async (e) => {
          e.preventDefault();
          await submitStepReview({
            rev: node.review,
            formEl: inspForm,
            radioName: "exec-insp-verdict",
            actorId: "exec-insp-actor",
            noteId: "exec-insp-note",
            saveBtnId: "exec-insp-save-btn",
            runId: run.id,
            selectedNodeId: nodeId,
          });
        });
        details.append(revWrap);
      } else {
        const revNote = document.createElement("div");
        revNote.className = "ic-insp-card";
        revNote.innerHTML = `<div class="ic-insp-section-lbl">Verification state</div><div class="ic-muted" style="font-size:12px;">${esc(`${node.review.execution_returned ? "Returned cleanly" : "Did not return cleanly"} · Practitioner review unavailable · ${node.review.independently_verified ? "Independently verified" : "Not independently verified"}`)}</div>`;
        details.append(revNote);
      }
    }

    // 4. 2-Column metadata grid (Timing + Configuration snapshot)
    const metaGrid = document.createElement("div");
    metaGrid.className = "ic-insp-meta-grid";
    const timingDiv = document.createElement("div");
    timingDiv.className = "ic-exec-timing-block";
    timingDiv.innerHTML = `<h4>Execution timing</h4>${renderTimingGridHtml(node.timing, legacyDiag, node)}<div class="ic-muted" style="font-size:10.5px;">Host start and runner return timestamps reflect the workstation clock and do not prove the exact moment an on-device activity occurred.</div>`;
    metaGrid.append(timingDiv);
    if (node.configuration_snapshot) {
      const snapWrap = document.createElement("div");
      snapWrap.innerHTML = renderConfigSnapshotHtml(node.configuration_snapshot);
      if (snapWrap.firstElementChild) metaGrid.append(snapWrap.firstElementChild);
    }
    details.append(metaGrid);

    if (Array.isArray(node.repetition_outcomes) && node.repetition_outcomes.length > 1) {
      const repCard = document.createElement("div");
      repCard.className = "ic-insp-card";
      const repLbl = document.createElement("div");
      repLbl.className = "ic-insp-section-lbl";
      repLbl.textContent = `Repetition history (${node.repetition_outcomes.length})`;
      repCard.append(repLbl);
      const repList = document.createElement("div");
      repList.className = "ic-insp-rep-list";
      for (const rep of node.repetition_outcomes) {
        const item = document.createElement("div");
        const rst = String(rep.state || "");
        const rvo = rep.review?.practitioner_review?.verification_outcome || "";
        const itemCls = (rst === "failed" || rvo === "contradicted") ? " is-fail" : (rst === "inconclusive" || rvo === "inconclusive" ? " is-review" : "");
        item.className = `ic-insp-rep-item${itemCls}`;
        const left = document.createElement("span");
        const revTag = rvo ? ` · Review: ${rvo}` : "";
        const repTs = rep.started_at
          ? ` · ${formatPractitionerTimestamp(rep.started_at, "UTC")}${rep.ended_at ? ` -> ${formatPractitionerTimestamp(rep.ended_at, "UTC")}` : ""}`
          : " · Not recorded";
        const repShot = rep.timing?.screenshot_captured_at
          ? ` · Screenshot: ${formatPractitionerTimestamp(rep.timing.screenshot_captured_at, "UTC")}`
          : "";
        const repIntended = rep.intended_activity?.available && rep.intended_activity.compact
          ? ` · ${rep.intended_activity.compact}`
          : "";
        left.textContent = `Iter ${rep.iteration || 1} · Rep ${rep.action_iteration || 1}/${rep.action_iteration_total || 1} — ${rst || "unknown"}${repTs}${repShot}${revTag}${repIntended}`;
        const right = document.createElement("span");
        right.className = "ic-muted";
        right.textContent = rep.outcome || rep.error || "";
        item.append(left, right);
        repList.append(item);
      }
      repCard.append(repList);
      details.append(repCard);
    }

    // 5. Recovery guidance & technical details
    if (diag.recovery_guidance && (diag.recovery_guidance.summary || (diag.recovery_guidance.steps || []).length || diag.recovery_guidance.retry_allowed_safely === false)) {
      const gBox = document.createElement("div");
      gBox.className = "ic-exec-guidance";
      gBox.style.marginBottom = "11px";
      if (diag.recovery_guidance.summary) {
        const strong = document.createElement("strong");
        strong.textContent = "Recovery guidance: ";
        gBox.append(strong, document.createTextNode(diag.recovery_guidance.summary));
      }
      if (Array.isArray(diag.recovery_guidance.steps) && diag.recovery_guidance.steps.length) {
        const ul = document.createElement("ul");
        for (const stepText of diag.recovery_guidance.steps) {
          const li = document.createElement("li");
          li.textContent = stepText;
          ul.append(li);
        }
        gBox.append(ul);
      }
      if (diag.recovery_guidance.retry_allowed_safely === false) {
        const warn = document.createElement("div");
        warn.className = "ic-exec-guidance-blocked";
        warn.textContent = diag.activity_started === false
          ? "Automatic retry disabled: inspect captured screen and resolve navigation/interruption state first."
          : "Automatic retry blocked: re-running is unsafe because the activity may have occurred on device.";
        gBox.append(warn);
      }
      details.append(gBox);
    }

    const technical = document.createElement("details");
    technical.className = "ic-details ic-exec-tech";
    const techHeading = document.createElement("summary");
    techHeading.textContent = "Technical details";
    const techObj = diag.technical || {};
    const rawTrace = String(techObj.traceback || legacyDiag.traceback || "").trim();
    const techLines = [
      deviceById(node.device_id)?.alias || node.device_id,
      node.started_at && "Started " + node.started_at,
      node.ended_at && "Ended " + node.ended_at,
      techObj.termination_reason === "host_timeout" || legacyDiag.termination_reason === "host_timeout" ? "Runner deadline reached" : "",
      techObj.termination_reason === "stop_requested" || legacyDiag.termination_reason === "stop_requested" ? "Operator stop requested" : "",
      techObj.foreground_package || legacyDiag.foreground_package,
      (techObj.observed_states || legacyDiag.observed_states)?.length && "Observed states " + (techObj.observed_states || legacyDiag.observed_states).join(", "),
      node.run_id && "Evidence run " + node.run_id,
      Object.keys(diag.parameters || legacyDiag.parameters || {}).length && JSON.stringify(diag.parameters || legacyDiag.parameters, null, 2),
      node.error, techObj.appium_error || legacyDiag.appium_error,
      ...(run.fitness?.attempt_history || []).filter((a) => a.node_id === node.node_id).map(
        (a) => "Iteration " + a.iteration + (Number(a.action_iteration || 1) > 1 || Number(a.action_iteration_total || 1) > 1 ? " · Repeat " + (a.action_iteration || 1) : "") +
          " · Attempt " + a.attempt + " · " + a.outcome_status +
          (a.evidence_persisted ? " · evidence stored" : "")
      ),
    ].filter(Boolean).join("\n");
    technical.append(techHeading);
    if (techLines) {
      const data = document.createElement("pre");
      data.className = "ic-log-pre";
      data.textContent = techLines;
      technical.append(data);
    }
    if (rawTrace) {
      const traceDet = document.createElement("details");
      traceDet.className = "ic-details ic-exec-traceback-details";
      const traceSum = document.createElement("summary");
      traceSum.textContent = "Raw technical traceback";
      const tracePre = document.createElement("pre");
      tracePre.className = "ic-log-pre";
      tracePre.textContent = rawTrace;
      traceDet.append(traceSum, tracePre);
      technical.append(traceDet);
    }
    details.append(technical);
    return details;
  };

  // Logs pane (always present in DOM for live runner polling)
  const logsCard = document.createElement("div");
  logsCard.id = "exec-insp-logs-pane";
  logsCard.className = "ic-insp-logs-card";
  logsCard.hidden = !state.inspViewLogs;
  const logsHead = document.createElement("div");
  logsHead.className = "ic-insp-pane-head";
  logsHead.innerHTML = `<h3 style="margin:0;font-size:15px;">Runner logs</h3><button type="button" id="exec-copy-logs-btn" class="ic-btn-xs">Copy logs</button>`;
  const log = document.createElement("pre");
  log.id = "run-log-pre";
  log.className = "ic-log-pre";
  log.textContent = run.log_text || "No logs available.";
  logsCard.append(logsHead, log);

  const stepPaneHost = document.createElement("div");
  stepPaneHost.id = "exec-insp-step-host";
  stepPaneHost.hidden = Boolean(state.inspViewLogs);

  const syncSelection = () => {
    for (const rowEl of $$(".ic-insp-step-row", railScroll)) {
      rowEl.classList.toggle("is-active", !state.inspViewLogs && rowEl.dataset.inspStepRow === state.inspSelectedNodeId);
    }
    $("#exec-insp-logs-btn", rail)?.classList.toggle("is-active", Boolean(state.inspViewLogs));
    logsCard.hidden = !state.inspViewLogs;
    stepPaneHost.hidden = Boolean(state.inspViewLogs);
    if (!state.inspViewLogs) {
      if (state.inspSelectedNodeId && nodes[state.inspSelectedNodeId]) {
        const rendered = renderRightStep(state.inspSelectedNodeId);
        stepPaneHost.replaceChildren(rendered);
      } else {
        stepPaneHost.innerHTML = `<div class="ic-insp-card ic-muted">No steps recorded for this execution yet.</div>`;
      }
    }
  };

  for (const nodeId of order) {
    const node = nodes[nodeId];
    const meta = run.node_meta?.[nodeId] || {};
    const diag = node.diagnostic_summary || {};
    const badge = deriveExecNodeBadge(node);
    const toneCls = execToneClassForBadge(badge.key);
    const appId = diag.app_id || meta.app_id || "";
    const devLabel = deviceById(node.device_id)?.alias || meta.device_alias || "";

    const row = document.createElement("div");
    row.className = "ic-insp-step-row";
    row.dataset.inspStepRow = nodeId;

    if (node.review?.available) {
      const cbWrap = document.createElement("label");
      cbWrap.className = "ic-insp-step-check";
      const cb = document.createElement("input");
      cb.type = "checkbox";
      cb.className = "ic-exec-batch-cb";
      cb.dataset.batchReviewNode = nodeId;
      cb.checked = state.inspBatchChecked.has(nodeId);
      cb.setAttribute("aria-label", `Select ${humanNodeLabelFromRun(run, nodeId)} for batch confirmation`);
      cb.addEventListener("change", () => {
        if (cb.checked) state.inspBatchChecked.add(nodeId);
        else state.inspBatchChecked.delete(nodeId);
      });
      cbWrap.append(cb);
      row.append(cbWrap);
    }

    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "ic-insp-step-btn";
    btn.dataset.inspPickNode = nodeId;
    const compactIntended = node.intended_activity?.available && node.intended_activity.compact
      ? node.intended_activity.compact
      : "";
    btn.innerHTML = `
      <span class="ic-insp-step-bar ${toneCls}" aria-hidden="true"></span>
      <span class="ic-insp-step-copy">
        <span class="ic-insp-step-top">
          <span class="ic-node-exec-glyph" aria-hidden="true">${execBadgeIconSvg(badge.key)}</span>
          ${appId ? appLogo(appId, 14) : ""}
          <span class="ic-insp-step-name">${esc(humanNodeLabelFromRun(run, nodeId))}</span>
        </span>
        ${compactIntended ? `<span class="ic-insp-step-intended" title="${esc(node.intended_activity.summary || compactIntended)}">${esc(compactIntended)}</span>` : ""}
        <span class="ic-insp-step-sub">
          <span>${esc(badge.label)}${devLabel ? ` · ${esc(devLabel)}` : ""}</span>
          <span>${esc(badge.durationText || "")}</span>
        </span>
      </span>
    `;
    btn.addEventListener("click", () => {
      state.inspSelectedNodeId = nodeId;
      state.inspViewLogs = false;
      syncSelection();
      detail.scrollTop = 0;
    });
    row.append(btn);
    railScroll.append(row);
  }

  const railFoot = document.createElement("div");
  railFoot.className = "ic-insp-rail-foot";
  const logsBtn = document.createElement("button");
  logsBtn.type = "button";
  logsBtn.id = "exec-insp-logs-btn";
  logsBtn.className = "ic-insp-logs-tab";
  logsBtn.innerHTML = `<span>Runner logs</span><span class="ic-muted" style="font-size:11px;color:inherit;opacity:0.8;">${run.log_text ? `${run.log_text.split(/\r?\n/).length} lines` : "Empty"}</span>`;
  logsBtn.addEventListener("click", () => {
    state.inspViewLogs = true;
    syncSelection();
    detail.scrollTop = 0;
  });
  railFoot.append(logsBtn);

  rail.append(railScroll, railFoot);
  detail.append(stepPaneHost, logsCard);
  syncSelection();

  split.append(rail, detail);
  shell.append(split);

  // Docked batch confirmation footer
  const reviewableIds = order.filter((nid) => nodes[nid]?.review?.available);
  if (reviewableIds.length > 0) {
    const batchBar = document.createElement("div");
    batchBar.className = "ic-exec-batch-bar ic-insp-footer-batch";
    batchBar.innerHTML = `
      <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;">
        <strong style="font-size:12px;">Batch practitioner confirmation (${reviewableIds.length} reviewable)</strong>
        <button type="button" id="exec-batch-select-awaiting" class="ic-btn-xs">Select awaiting review</button>
      </div>
      <div class="ic-exec-batch-controls">
        <select id="exec-batch-verdict" aria-label="Batch practitioner verdict">
          <option value="confirmed">I observed the intended activity</option>
          <option value="contradicted">The intended activity did not occur</option>
          <option value="inconclusive">Unable to confirm</option>
        </select>
        <input id="exec-batch-actor" type="text" maxlength="80" value="${esc(getStoredReviewer())}" placeholder="practitioner" aria-label="Reviewer">
        <input id="exec-batch-note" type="text" maxlength="400" placeholder="Optional observation note" aria-label="Optional observation note">
        <button type="button" id="exec-batch-submit-btn" class="ic-pill ic-pill-run">Confirm selected</button>
      </div>
    `;
    shell.append(batchBar);
  }

  body.replaceChildren(shell);

  $("#exec-copy-logs-btn", body)?.addEventListener("click", () => {
    navigator.clipboard?.writeText(log.textContent || "").then(() => toast("Runner logs copied.")).catch(() => {});
  });

  $("#exec-batch-select-awaiting", body)?.addEventListener("click", () => {
    for (const cb of $$(".ic-exec-batch-cb", body)) {
      const nid = cb.dataset.batchReviewNode;
      const rn = nodes[nid];
      const prOut = rn?.review?.practitioner_review?.verification_outcome || "";
      const rep = rn?.repetition_summary || {};
      const eligibleState = ["passed", "inconclusive"].includes(String(rn?.state || ""));
      const want = Boolean(
        eligibleState
        && rn?.review?.available
        && rn?.review?.subject_sha256
        && (!prOut || prOut === "inconclusive")
        && !rep.has_earlier_failure
        && !rep.has_earlier_rejection
      );
      cb.checked = want;
      if (want) state.inspBatchChecked.add(nid);
      else state.inspBatchChecked.delete(nid);
    }
  });
  $("#exec-batch-submit-btn", body)?.addEventListener("click", async () => {
    const selectedCbs = $$(".ic-exec-batch-cb:checked", body);
    if (!selectedCbs.length) {
      toast("Select at least one reviewable step first.", true);
      return;
    }
    const operator_verdict = $("#exec-batch-verdict", body)?.value || "confirmed";
    if (operator_verdict === "confirmed") {
      const blocked = selectedCbs.filter((cb) => {
        const rn = nodes[cb.dataset.batchReviewNode];
        const prOut = rn?.review?.practitioner_review?.verification_outcome || "";
        const rep = rn?.repetition_summary || {};
        return rn?.state === "failed" || prOut === "contradicted" || rep.has_earlier_failure || rep.has_earlier_rejection;
      });
      if (blocked.length) {
        toast("Failed or previously rejected steps cannot be batch-confirmed. Review those steps individually.", true);
        return;
      }
    }
    const actor = ($("#exec-batch-actor", body)?.value || "").trim() || "practitioner";
    const observed_note = ($("#exec-batch-note", body)?.value || "").trim();
    const items = selectedCbs.map((cb) => {
      const rev = nodes[cb.dataset.batchReviewNode]?.review;
      if (!rev?.available) return null;
      return {
        run_id: rev.run_id,
        step_id: rev.step_id,
        attempt_id: rev.attempt_id,
        subject_sha256: rev.subject_sha256,
        operator_verdict,
        actor,
        observed_note,
      };
    }).filter(Boolean);
    if (!items.length) return;
    const btn = $("#exec-batch-submit-btn", body);
    if (btn) btn.disabled = true;
    try {
      setStoredReviewer(actor);
      await api("runs/verify-steps-batch", { items });
      const refreshed = await api(`scenario-runs/${encodeURIComponent(run.id)}`);
      if (state.activeRun && state.activeRun.id === run.id) {
        state.activeRun = refreshed;
      }
      renderCanvas();
      openExecutionInspector(refreshed, history, null, body._inspOpts || {});
      void refreshRunsSummaryBadge();
      if (state.recording?.id) void refreshRecording();
      void validateCurrentScenario(true);
      playSound("interface", "save");
      toast(`Saved confirmation for ${items.length} step${items.length === 1 ? "" : "s"}.`);
    } catch (err) {
      toast(err.message, true);
    } finally {
      if (btn) btn.disabled = false;
    }
  });

  if (!dlg.open) dlg.showModal();
}


function countRunFinishedNodes(run) {
  return Object.values(run?.nodes || {}).filter((v) =>
    ["passed", "failed", "inconclusive", "skipped", "cancelled"].includes(v?.state)
  ).length;
}

function startRunPolling() {
  clearInterval(pollTimer);
  pollTimer = setInterval(async () => {
    const expectedRunId = state.activeRunId;
    if (!expectedRunId) return;
    try {
      const prevFinished = countRunFinishedNodes(state.activeRun);
      const srun = await api(`scenario-runs/${encodeURIComponent(expectedRunId)}`);
      if (state.activeRunId !== expectedRunId) return;
      state.activeRun = srun;
      state.lastRunId = srun.id;
      renderCanvas();
      if (state.execPopoverNodeId && !$("#exec-node-popover")?.hidden) {
        const pop = $("#exec-node-popover");
        if (!pop.contains(document.activeElement)) {
          openExecNodePopover(state.execPopoverNodeId);
        }
      }
      if (state.recording?.status === "recording") void refreshRecording();
      if (!["running", "cancelling"].includes(srun.state)) {
        clearInterval(pollTimer);
        $("#run-btn").hidden = false;
        $("#run-mode-btn").hidden = false;
        $("#cancel-btn").hidden = true;
        const nodesVals = Object.values(srun.nodes || {});
        const anyFailedNode = nodesVals.some((v) => v?.state === "failed" || v?.review?.practitioner_review?.verification_outcome === "contradicted");
        const hasInconc = nodesVals.some((v) =>
          v?.state === "inconclusive" || v?.review?.practitioner_review?.verification_outcome === "inconclusive"
        );
        const verStatus = srun.fitness?.verification_status || srun.verification_status;
        if (srun.state === "cancelled") {
          playSound("execution", "stop");
        } else if (srun.state === "failed" || anyFailedNode) {
          playSound("alerts", "error");
        } else if (srun.state === "completed_with_review" || hasInconc || verStatus === "needs_review") {
          playSound("execution", "review");
        } else if (srun.state === "completed") {
          playSound("execution", "complete");
        }
        toast(`Scenario finished: ${srun.summary}`);
        void validateCurrentScenario(true);
        void refreshRecording();
        void refreshRunsSummaryBadge();
      } else if (countRunFinishedNodes(srun) > prevFinished) {
        playSound("execution", "step");
      }
      if ($("#aux-dialog").open && $("#run-log-pre")) {
        const body = $("#aux-dialog-body");
        if (body.dataset.runInspector === srun.id) {
          if (!["running", "cancelling"].includes(srun.state)) openExecutionInspector(srun, body._runHistory);
          else $("#run-log-pre").textContent = srun.log_text || "Waiting for output...";
        }
      }
    } catch { /* keep polling */ }
  }, 1500);
}

function closePopovers(except = "") {
  for (const id of ["device-popover", "load-popover", "more-popover", "quick-search-pop", "quick-device-pop", "run-mode-popover", "var-picker-pop", "override-picker-pop", "card-more-pop", "rec-start-pop", "sound-popover"]) {
    if (id !== except) $(`#${id}`)?.setAttribute("hidden", "");
  }
  if (except !== "exec-node-popover") closeExecNodePopover();
  if (except !== "card-more-pop") $("#node-card-more")?.setAttribute("aria-expanded", "false");
  if (except !== "sound-popover") $("#sound-btn")?.setAttribute("aria-expanded", "false");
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
    return `<button type="button" class="ic-menu-item" data-qs-app="${esc(aid)}" data-qs-action="${esc(act.id)}" title="${esc(compat?.reason || act.description || "")}">` +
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
  quickSearchAnchor = screenToCanvas(clientX, clientY);
  $("#quick-search-input").value = "";
  renderQuickSearchList();
  $("#quick-search-input").focus();
}

function openQuickDevicePicker(nodeId, anchorEl) {
  closePopovers("quick-device-pop");
  quickDeviceNodeId = nodeId;
  const node = state.scenario.nodes.find((n) => n.id === nodeId);
  if (!node) return;
  const vpRect = $("#canvas-viewport").getBoundingClientRect();
  const r = anchorEl.getBoundingClientRect();
  const pop = $("#quick-device-pop");
  pop._returnFocusEl = anchorEl || null;
  pop.innerHTML = `<div class="ic-pop-head"><strong>Switch phone</strong></div>` +
    (state.devices.length
      ? state.devices.map((d) =>
          `<button type="button" class="ic-menu-item" data-qd-pick="${esc(d.id)}">` +
          `<span><span class="ic-dot" style="background-color:${esc(d.color)}"></span> ${esc(d.alias)}</span>` +
          `<span class="ic-muted">${d.id === node.device_id ? "active" : (d.state === "device" ? "online" : "offline")}</span></button>`
        ).join("")
      : `<div class="ic-muted">No phones registered.</div>`);
  const topBar = $(".ic-top-controls");
  const minTop = topBar ? Math.max(58, Math.round(topBar.getBoundingClientRect().bottom - vpRect.top + 8)) : 58;
  pop.style.left = `${Math.max(12, Math.min(vpRect.width - 230, r.left - vpRect.left))}px`;
  pop.style.top = `${Math.max(minTop, Math.min(vpRect.height - 190, r.bottom - vpRect.top + 6))}px`;
  pop.style.right = "auto";
  pop.hidden = false;
}

function openLoadPopover() {
  const pop = $("#load-popover");
  const willOpen = pop.hidden;
  closePopovers(willOpen ? "load-popover" : "");
  const scnItems = state.savedScenarios.map((s) =>
    `<button type="button" class="ic-menu-item" data-load-scenario="${esc(s.id)}">` +
    `<span>${esc(s.name)}</span><span class="ic-muted">r${s.revision} · ${s.node_count} action${s.node_count === 1 ? "" : "s"}</span></button>`
  ).join("");
  const tplItems = state.savedTemplates.map((t) =>
    `<button type="button" class="ic-menu-item" data-load-template="${esc(t.id)}">` +
    `<span>${esc(t.name)}</span><span class="ic-muted">template</span></button>`
  ).join("");
  $("#load-list").innerHTML = (scnItems || `<div class="ic-muted">No saved scenarios yet.</div>`) +
    (tplItems ? `<div class="ic-pop-head"><strong>Convert template</strong></div>${tplItems}` : "");
  pop.hidden = !willOpen;
  $("#load-btn").setAttribute("aria-expanded", String(!pop.hidden));
}

function openEvolutionModal() {
  $("#aux-dialog")?.classList.remove("ic-dialog-wide", "ic-dialog-wide-bp", "ic-dialog-wide-exec", "ic-dialog-wide-runs");
  $("#aux-dialog-title").textContent = "Evolution & control flow";
  $("#aux-dialog-body").innerHTML = `
    <p class="ic-muted">Evolutionary scenario generation and workspace control-flow status.</p>
    <section class="ic-form-section">
      <h3>Control-flow blocks (unavailable)</h3>
      <p class="ic-capability-note" style="margin-bottom:8px;">Loop, Condition, and Parallel blocks cannot be executed in this experimental alpha and are disabled. Use per-action <strong>Repeat</strong> overrides, <strong>Run ×N</strong>, or conditional edges (<code>on_success</code> / <code>on_failure</code>) instead.</p>
      <div class="ic-chip-pool">
        <button type="button" class="ic-chip is-unsupported" data-ctrl="loop" disabled aria-disabled="true" title="Loop blocks cannot be executed in this alpha; use action Repeat overrides or Run ×N.">Loop</button>
        <button type="button" class="ic-chip is-unsupported" data-ctrl="condition" disabled aria-disabled="true" title="Condition blocks cannot be executed in this alpha; use edge conditions on connections.">Condition</button>
        <button type="button" class="ic-chip is-unsupported" data-ctrl="parallel" disabled aria-disabled="true" title="Parallel blocks cannot be executed in this alpha.">Parallel</button>
      </div>
    </section>
    <section class="ic-form-section">
      <h3>Evolutionary generation</h3>
      <div class="ic-field"><label>Deterministic seed</label>
        <input id="evo-seed" type="number" value="${state.scenario.seed || 42}">
      </div>
      <div class="ic-dialog-actions">
        <button type="button" id="evo-generate-btn" class="ic-pill">Generate seeded</button>
        <button type="button" id="evo-mutate-btn" class="ic-pill ic-pill-run">Mutate current</button>
      </div>
    </section>
  `;
  $("#aux-dialog").showModal();
}

// --- Event Wiring ---
function setupEvents() {
  // Inventory Search & Selection
  $("#inv-search").addEventListener("input", (e) => {
    const val = e.target.value;
    if (state.inventoryTab === "blueprints") state.bpSearch = val;
    else state.actSearch = val;
    state.search = val;
    renderInventory();
  });
  $("#platform-filter")?.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-platform-filter]");
    if (!btn) return;
    const pref = readInventoryPref() || { apps: {} };
    state.platformFilter = btn.dataset.platformFilter || "all";
    state.selectedAppId = resolveAppSelection(state.platformFilter, pref.apps?.[state.platformFilter]);
    saveInventoryPref();
    renderInventory();
  });
  $("#origin-filter").addEventListener("click", (e) => {
    const btn = e.target.closest("[data-origin-filter]");
    if (!btn) return;
    state.originFilter = btn.dataset.originFilter;
    const current = state.apps[state.selectedAppId];
    if (current && !matchesOrigin(current)) state.selectedAppId = "";
    renderInventory();
  });
  $("#app-chips").addEventListener("click", (e) => {
    const btn = e.target.closest("[data-select-app]");
    if (!btn) return;
    const chosen = btn.dataset.selectApp ?? "";
    state.selectedAppId = chosen && state.selectedAppId === chosen ? "" : chosen;
    saveInventoryPref();
    renderInventory();
  });

  $("#compat-only-btn")?.addEventListener("click", async () => {
    state.compatibleOnly = !state.compatibleOnly;
    const selId = state.selectedNodes.size === 1 ? Array.from(state.selectedNodes)[0] : "";
    if (state.compatibleOnly && selId && state.nextCompat?.selected_node_id !== selId) {
      await refreshNextCompat();
    } else {
      renderInventory();
    }
    if (!$("#quick-search-pop").hidden) renderQuickSearchList();
  });

  $("#apps-manage-btn")?.addEventListener("click", () => {
    void openIntegrationsModal(state.defaultDeviceId, state.selectedAppId, "discover");
  });

  $("#inv-tab-actions")?.addEventListener("click", () => switchInventoryTab("actions"));
  $("#inv-tab-blueprints")?.addEventListener("click", () => switchInventoryTab("blueprints"));
  $("#bp-view-grid")?.addEventListener("click", () => {
    state.bpViewMode = "grid";
    renderBlueprintInventory();
  });
  $("#bp-view-list")?.addEventListener("click", () => {
    state.bpViewMode = "list";
    renderBlueprintInventory();
  });
  $("#new-book-btn")?.addEventListener("click", () => openBookModal(null, { parentBookId: state.currentBookId || "" }));
  $("#bp-import-btn")?.addEventListener("click", openImportBlueprintModal);
  $("#import-bp-more-btn")?.addEventListener("click", () => {
    $("#more-popover").hidden = true;
    openImportBlueprintModal();
  });
  $("#save-bp-btn")?.addEventListener("click", openSaveBlueprintModal);
  $("#expand-all-bp-btn")?.addEventListener("click", expandAllBlueprints);

  // Blueprint Library Navigation, Drag-to-Canvas, and Drag-to-Book Organization
  let draggingLibraryItem = null;
  const clearLibDrops = () => {
    for (const el of $$(".ic-bp-drop-target")) el.classList.remove("ic-bp-drop-target");
  };
  const handleLibraryDrop = async (targetBookId) => {
    if (!draggingLibraryItem) return;
    const { kind, id } = draggingLibraryItem;
    draggingLibraryItem = null;
    clearLibDrops();
    if (kind === "bp") {
      try {
        const res = await api(`blueprints/${encodeURIComponent(id)}/move`, { book_id: targetBookId });
        await refreshBlueprintLibrary();
        const dest = targetBookId ? ((state.blueprintBooks || []).find((b) => b.id === targetBookId)?.name || "book") : "Main library";
        toast(`Moved '${res.name}' to ${dest}.`);
      } catch (err) {
        toast(err.message, true);
      }
    } else if (kind === "book" && id !== targetBookId) {
      try {
        const res = await api(`blueprint-books/${encodeURIComponent(id)}/move`, { parent_book_id: targetBookId });
        await refreshBlueprintLibrary();
        toast(`Moved book '${res.name}'.`);
      } catch (err) {
        toast(err.message, true);
      }
    }
  };

  $("#bp-breadcrumb")?.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-open-book]");
    if (!btn) return;
    state.currentBookId = btn.dataset.openBook ?? "";
    renderInventory();
  });
  $("#bp-breadcrumb")?.addEventListener("dragover", (e) => {
    const target = e.target.closest("[data-drop-book]");
    if (!target || !draggingLibraryItem) return;
    e.preventDefault();
    clearLibDrops();
    target.classList.add("ic-bp-drop-target");
  });
  $("#bp-breadcrumb")?.addEventListener("dragleave", clearLibDrops);
  $("#bp-breadcrumb")?.addEventListener("drop", (e) => {
    const target = e.target.closest("[data-drop-book]");
    if (!target || !draggingLibraryItem) return;
    e.preventDefault();
    void handleLibraryDrop(target.dataset.dropBook ?? "");
  });

  $("#blueprint-list")?.addEventListener("dragstart", (e) => {
    const bpItem = e.target.closest("[data-drag-bp]");
    if (bpItem) {
      draggingInventory = { kind: "blueprint", bpId: bpItem.dataset.dragBp };
      draggingLibraryItem = { kind: "bp", id: bpItem.dataset.dragBp };
      e.dataTransfer.setData("application/x-puma-blueprint", JSON.stringify({ bpId: bpItem.dataset.dragBp }));
      return;
    }
    const bkItem = e.target.closest("[data-drag-book]");
    if (bkItem) {
      draggingLibraryItem = { kind: "book", id: bkItem.dataset.dragBook };
      e.dataTransfer.setData("application/x-puma-book", JSON.stringify({ bookId: bkItem.dataset.dragBook }));
    }
  });
  $("#blueprint-list")?.addEventListener("dragover", (e) => {
    const dropBook = e.target.closest("[data-drop-book]");
    if (!dropBook || !draggingLibraryItem) return;
    if (draggingLibraryItem.kind === "book" && draggingLibraryItem.id === dropBook.dataset.dropBook) return;
    e.preventDefault();
    clearLibDrops();
    dropBook.classList.add("ic-bp-drop-target");
  });
  $("#blueprint-list")?.addEventListener("dragleave", (e) => {
    if (!e.target.closest("[data-drop-book]")) clearLibDrops();
  });
  $("#blueprint-list")?.addEventListener("drop", (e) => {
    const dropBook = e.target.closest("[data-drop-book]");
    if (!dropBook || !draggingLibraryItem) return;
    e.preventDefault();
    void handleLibraryDrop(dropBook.dataset.dropBook ?? "");
  });
  $("#blueprint-list")?.addEventListener("dragend", () => {
    draggingInventory = null;
    draggingLibraryItem = null;
    snapTarget = null;
    clearLibDrops();
    $("#snap-hint").hidden = true;
    for (const el of $$(".ic-node")) el.classList.remove("ic-snap-ready", "ic-snap-blocked");
  });
  $("#blueprint-list")?.addEventListener("click", (e) => {
    if (e.target.closest("#new-book-tile-btn")) {
      openBookModal(null, { parentBookId: state.currentBookId || "" });
      return;
    }
    const editBookBtn = e.target.closest("[data-edit-book]");
    if (editBookBtn) {
      const bk = (state.blueprintBooks || []).find((b) => b.id === editBookBtn.dataset.editBook);
      if (bk) openBookModal(bk);
      return;
    }
    const inspBpBtn = e.target.closest("[data-inspect-bp]");
    if (inspBpBtn) {
      void openInspectBlueprintModal(inspBpBtn.dataset.inspectBp);
      return;
    }
    const addBpBtn = e.target.closest("[data-add-bp]");
    if (addBpBtn) {
      if (guardMatchingRunOverlayEdit("add blueprint node")) return;
      const bp = (state.blueprints || []).find((b) => b.id === addBpBtn.dataset.addBp);
      if (!bp) return;
      const rect = $("#canvas-viewport").getBoundingClientRect();
      const offset = (state.scenario.nodes.length % 5) * 28;
      const pt = screenToCanvas(rect.left + rect.width * 0.40 + offset, rect.top + rect.height * 0.38 + offset);
      spawnBlueprintNode(bp, pt.x, pt.y);
      return;
    }
    const openBookEl = e.target.closest("[data-open-book]");
    if (openBookEl) {
      state.currentBookId = openBookEl.dataset.openBook ?? "";
      renderInventory();
      return;
    }
    const item = e.target.closest("[data-drag-bp]");
    if (!item) return;
    if (guardMatchingRunOverlayEdit("add blueprint node")) return;
    const bp = (state.blueprints || []).find((b) => b.id === item.dataset.dragBp);
    if (!bp) return;
    const rect = $("#canvas-viewport").getBoundingClientRect();
    const offset = (state.scenario.nodes.length % 5) * 28;
    const pt = screenToCanvas(rect.left + rect.width * 0.40 + offset, rect.top + rect.height * 0.38 + offset);
    spawnBlueprintNode(bp, pt.x, pt.y);
  });

  // Drag / Click from Inventory onto Canvas
  $("#action-chips").addEventListener("dragstart", (e) => {
    const chip = e.target.closest("[data-drag-action]");
    if (!chip) return;
    draggingInventory = { kind: "action", appId: chip.dataset.dragApp, actionId: chip.dataset.dragAction };
    e.dataTransfer.setData("application/x-puma-action", JSON.stringify(draggingInventory));
  });
  $("#action-chips").addEventListener("dragend", () => {
    draggingInventory = null;
    snapTarget = null;
    $("#snap-hint").hidden = true;
    for (const el of $$(".ic-node")) el.classList.remove("ic-snap-ready", "ic-snap-blocked");
  });
  $("#action-chips").addEventListener("click", (e) => {
    const chip = e.target.closest("[data-drag-action]");
    if (!chip) return;
    if (guardMatchingRunOverlayEdit("add actions")) return;
    const rect = $("#canvas-viewport").getBoundingClientRect();
    const offset = (state.scenario.nodes.length % 5) * 28;
    const pt = screenToCanvas(rect.left + rect.width * 0.42 + offset, rect.top + rect.height * 0.42 + offset);
    spawnActionNode(chip.dataset.dragApp, chip.dataset.dragAction, pt.x, pt.y);
  });
  $("#action-chips").addEventListener("keydown", (e) => {
    const chip = e.target.closest("[data-drag-action]");
    if (!chip || (e.key !== "Enter" && e.key !== " ")) return;
    e.preventDefault();
    chip.click();
  });
  $("#node-layer")?.addEventListener("keydown", (e) => {
    const missingBtn = e.target.closest("[data-missing-node]");
    if (missingBtn && (e.key === "Enter" || e.key === " ")) {
      e.preventDefault();
      e.stopPropagation();
      if (guardMatchingRunOverlayEdit("edit node inputs")) return;
      const mf = missingBtn.dataset.missingField ? `in:${missingBtn.dataset.missingField}` : "";
      void openNodeConfig(missingBtn.dataset.missingNode, { focusField: mf });
      return;
    }
    const nodeEl = e.target.closest(".ic-node");
    if (!nodeEl || e.target !== nodeEl || (e.key !== "Enter" && e.key !== " ")) return;
    e.preventDefault();
    if (isMatchingRunOverlayActive()) {
      if (state.activeRun?.nodes?.[nodeEl.dataset.nodeId]) {
        openExecNodePopover(nodeEl.dataset.nodeId, nodeEl);
      } else {
        void guardMatchingRunOverlayEdit("edit node configuration");
      }
    } else {
      void openNodeConfig(nodeEl.dataset.nodeId);
    }
  });

  const vp = $("#canvas-viewport");
  vp.addEventListener("dragover", (e) => {
    const isActionDrag = e.dataTransfer.types.includes("application/x-puma-action");
    const isBpDrag = e.dataTransfer.types.includes("application/x-puma-blueprint");
    if (!isActionDrag && !isBpDrag) return;
    e.preventDefault();
    const hint = $("#snap-hint");
    snapTarget = null;
    for (const el of $$(".ic-node")) el.classList.remove("ic-snap-ready", "ic-snap-blocked");
    if (draggingInventory && state.selectedNodes.size === 1) {
      const selId = Array.from(state.selectedNodes)[0];
      const sel = state.scenario.nodes.find((n) => n.id === selId);
      if (sel) {
        const pt = screenToCanvas(e.clientX, e.clientY);
        const nearSel = pt.x >= sel.x + 50 && pt.x <= sel.x + 440 && Math.abs(pt.y - (sel.y + 24)) <= 115;
        if (nearSel) {
          const compat = draggingInventory.kind === "blueprint"
            ? state.bpNextCompat?.blueprints?.[draggingInventory.bpId]
            : state.nextCompat?.apps?.[draggingInventory.appId]?.[draggingInventory.actionId];
          const blocked = compat?.status === "incompatible";
          const xOffset = sel.kind === "blueprint" ? 280 : 240;
          const yTaken = state.scenario.nodes.some((n) => n.id !== sel.id && Math.abs(n.x - (sel.x + xOffset)) < 120 && Math.abs(n.y - sel.y) < 60);
          snapTarget = {
            nodeId: sel.id,
            blocked,
            x: sel.x + xOffset,
            y: yTaken ? sel.y + 92 : sel.y,
            reason: compat?.reason || (blocked ? "Incompatible direct successor." : `Snap & connect after ${sel.label}`),
          };
          const selEl = $(`.ic-node[data-node-id="${CSS.escape(sel.id)}"]`);
          selEl?.classList.add(blocked ? "ic-snap-blocked" : "ic-snap-ready");
          hint.textContent = blocked ? `Cannot connect: ${compat.reason}` : `Snap & connect after ${sel.label}`;
          hint.classList.toggle("ic-snap-hint-blocked", blocked);
          hint.style.left = `${e.clientX + 14}px`;
          hint.style.top = `${e.clientY + 14}px`;
          hint.hidden = false;
          if (blocked) e.dataTransfer.dropEffect = "none";
          return;
        }
      }
    }
    hint.hidden = true;
  });
  vp.addEventListener("dragleave", (e) => {
    if (e.target === vp) {
      snapTarget = null;
      $("#snap-hint").hidden = true;
      for (const el of $$(".ic-node")) el.classList.remove("ic-snap-ready", "ic-snap-blocked");
    }
  });
  vp.addEventListener("drop", (e) => {
    const rawAct = e.dataTransfer.getData("application/x-puma-action");
    const rawBp = e.dataTransfer.getData("application/x-puma-blueprint");
    $("#snap-hint").hidden = true;
    for (const el of $$(".ic-node")) el.classList.remove("ic-snap-ready", "ic-snap-blocked");
    if (!rawAct && !rawBp) return;
    e.preventDefault();
    if (guardMatchingRunOverlayEdit("drop new items onto the canvas")) {
      snapTarget = null;
      draggingInventory = null;
      return;
    }
    const snap = snapTarget;
    snapTarget = null;
    draggingInventory = null;
    if (snap?.blocked) {
      toast(snap.reason || "Cannot connect incompatible direct successor.", true);
      return;
    }
    const pt = screenToCanvas(e.clientX, e.clientY);
    if (rawBp) {
      const { bpId } = JSON.parse(rawBp);
      const bp = (state.blueprints || []).find((b) => b.id === bpId);
      if (snap && !snap.blocked) spawnBlueprintNode(bp, snap.x, snap.y, snap.nodeId);
      else spawnBlueprintNode(bp, pt.x - 110, pt.y - 24);
      return;
    }
    const { appId, actionId } = JSON.parse(rawAct);
    if (snap && !snap.blocked) {
      spawnActionNode(appId, actionId, snap.x, snap.y, snap.nodeId);
      return;
    }
    spawnActionNode(appId, actionId, pt.x - 75, pt.y - 20);
  });

  // Canvas Pointer Interactions (Pan, Node Drag, Port Wire, Marquee Select, Quick Device Swap)
  vp.addEventListener("pointerdown", (e) => {
    if (e.target.closest(".ic-top-controls, .ic-run-overlay, .ic-exec-popover, .ic-sound-wrap, .ic-bottom-controls, .ic-popover, .ic-suggestion-bar, .ic-test-stepper, .ic-rec-panel, .ic-node-card, .ic-var-pop, .ic-card-more-pop")) {
      if (e.target.closest(".ic-node-card") && !e.target.closest("[data-open-var], #sc-add-ovr-btn, #node-card-more")) {
        for (const id of ["var-picker-pop", "override-picker-pop", "card-more-pop"]) {
          $(`#${id}`)?.setAttribute("hidden", "");
        }
        $("#node-card-more")?.setAttribute("aria-expanded", "false");
      }
      return;
    }
    closePopovers();
    if (!$("#node-card")?.hidden && isNodeCardDirty()) {
      requestCloseNodeCard();
      return;
    }
    closeNodeCard();

    const outPort = e.target.closest(".ic-port-out");
    if (outPort) {
      if (guardMatchingRunOverlayEdit("connect nodes")) return;
      const pt = screenToCanvas(e.clientX, e.clientY);
      dragMode = "wire";
      wireTemp = { fromNode: outPort.dataset.node, toX: pt.x, toY: pt.y };
      vp.classList.add("ic-wiring");
      return;
    }

    const bpToggle = e.target.closest("[data-bp-toggle]");
    if (bpToggle) {
      toggleBlueprintExpanded(bpToggle.dataset.bpToggle);
      return;
    }
    const bpRepPick = e.target.closest("[data-bp-rep-pick]");
    if (bpRepPick) {
      state.bpActiveRep = {
        ...(state.bpActiveRep || {}),
        [bpRepPick.dataset.bpRepPick]: Number(bpRepPick.dataset.bpRep || 1),
      };
      renderCanvas();
      return;
    }
    const bpUpgrade = e.target.closest("[data-bp-upgrade]");
    if (bpUpgrade) {
      if (guardMatchingRunOverlayEdit("upgrade blueprint")) return;
      void openBlueprintDiffModal(bpUpgrade.dataset.bpUpgrade);
      return;
    }
    const bpStepFix = e.target.closest("[data-fix-bp-step]");
    if (bpStepFix) {
      if (guardMatchingRunOverlayEdit("modify blueprint step")) return;
      try {
        const fx = JSON.parse(bpStepFix.dataset.fixBpStep || "{}");
        if (fx?.kind) void applyFix(fx);
      } catch { /* ignore */ }
      return;
    }

    const nodeEl = e.target.closest(".ic-node");
    if (nodeEl) {
      const nid = nodeEl.dataset.nodeId;
      const quickDev = e.target.closest("[data-quick-device]");
      const fixBtn = e.target.closest("[data-fix-node]");
      const execBtn = e.target.closest("[data-inspect-exec-node]");
      const missingBtn = e.target.closest("[data-missing-node]");
      if (e.shiftKey) {
        if (state.selectedNodes.has(nid)) state.selectedNodes.delete(nid);
        else state.selectedNodes.add(nid);
      } else if (!state.selectedNodes.has(nid)) {
        state.selectedNodes = new Set([nid]);
      }
      state.selectedEdgeId = "";
      for (const el of $$(".ic-node")) {
        el.classList.toggle("ic-selected", state.selectedNodes.has(el.dataset.nodeId));
      }
      renderRunModeControl();
      void refreshNextCompat();
      const startPt = screenToCanvas(e.clientX, e.clientY);
      const origins = Object.fromEntries(
        Array.from(state.selectedNodes).map((id) => {
          const n = state.scenario.nodes.find((x) => x.id === id);
          return [id, { x: n.x, y: n.y }];
        })
      );
      dragMode = {
        type: "nodes",
        startPt,
        origins,
        snapshotted: false,
        quickDeviceId: quickDev?.dataset.quickDevice || "",
        fixNodeId: fixBtn?.dataset.fixNode || "",
        execInspectNodeId: execBtn?.dataset.inspectExecNode || "",
        execAnchorEl: execBtn || null,
        missingNodeId: missingBtn?.dataset.missingNode || "",
        missingField: missingBtn?.dataset.missingField || "",
      };
      return;
    }

    const edgeEl = e.target.closest(".ic-edge-path");
    if (edgeEl) {
      state.selectedEdgeId = edgeEl.dataset.edgeId;
      state.selectedNodes.clear();
      state.nextCompat = null;
      renderInventory();
      renderCanvas();
      return;
    }

    const badgeBtn = e.target.closest("[data-edge-badge]");
    if (badgeBtn) {
      if (guardMatchingRunOverlayEdit("change edge condition")) return;
      const edge = state.scenario.edges.find((x) => x.id === badgeBtn.dataset.edgeBadge);
      if (edge) {
        snapshotHistory();
        const order = ["always", "on_success", "on_failure"];
        edge.condition = order[(order.indexOf(edge.condition || "always") + 1) % order.length];
        state.selectedEdgeId = edge.id;
        renderCanvas();
      }
      return;
    }

    // Empty canvas: Shift = Marquee select, else Pan
    state.selectedEdgeId = "";
    if (!e.shiftKey) state.selectedNodes.clear();
    if (e.shiftKey) {
      dragMode = { type: "marquee", startX: e.clientX, startY: e.clientY };
    } else {
      dragMode = { type: "pan", startX: e.clientX, startY: e.clientY, origPanX: state.panX, origPanY: state.panY };
      vp.classList.add("ic-panning");
    }
    state.nextCompat = null;
    renderInventory();
    renderCanvas();
  });

  window.addEventListener("pointermove", (e) => {
    if (!dragMode) return;
    if (dragMode === "wire") {
      const pt = screenToCanvas(e.clientX, e.clientY);
      wireTemp.toX = pt.x;
      wireTemp.toY = pt.y;
      renderCanvas();
    } else if (dragMode.type === "pan") {
      state.panX = dragMode.origPanX + (e.clientX - dragMode.startX);
      state.panY = dragMode.origPanY + (e.clientY - dragMode.startY);
      renderCanvas();
    } else if (dragMode.type === "nodes") {
      if (isMatchingRunOverlayActive()) return;
      const pt = screenToCanvas(e.clientX, e.clientY);
      const dx = pt.x - dragMode.startPt.x;
      const dy = pt.y - dragMode.startPt.y;
      if (Math.abs(dx) < 1 && Math.abs(dy) < 1) return;
      if (!dragMode.snapshotted) {
        snapshotHistory();
        dragMode.snapshotted = true;
      }
      for (const [id, orig] of Object.entries(dragMode.origins)) {
        const n = state.scenario.nodes.find((x) => x.id === id);
        if (n) { n.x = Math.round(orig.x + dx); n.y = Math.round(orig.y + dy); }
      }
      renderCanvas();
    } else if (dragMode.type === "marquee") {
      const rect = vp.getBoundingClientRect();
      const x1 = Math.min(dragMode.startX, e.clientX) - rect.left;
      const y1 = Math.min(dragMode.startY, e.clientY) - rect.top;
      const w = Math.abs(e.clientX - dragMode.startX);
      const h = Math.abs(e.clientY - dragMode.startY);
      const m = $("#marquee");
      m.hidden = false;
      m.style.left = `${x1}px`;
      m.style.top = `${y1}px`;
      m.style.width = `${w}px`;
      m.style.height = `${h}px`;
    }
  });

  window.addEventListener("pointerup", async (e) => {
    if (!dragMode) return;
    if (dragMode === "wire") {
      const targetNode = e.target.closest(".ic-node");
      const inPort = e.target.closest(".ic-port-in");
      const toId = inPort?.dataset.node || targetNode?.dataset.nodeId;
      const fromId = wireTemp?.fromNode;
      wireTemp = null;
      dragMode = null;
      vp.classList.remove("ic-wiring");
      if (fromId && toId && toId !== fromId && !state.scenario.edges.some((x) => x.from === fromId && x.to === toId)) {
        const toNode = state.scenario.nodes.find((x) => x.id === toId);
        const wouldCreateCycle = () => {
          const adj = new Map();
          for (const edge of state.scenario.edges) {
            if (!adj.has(edge.from)) adj.set(edge.from, []);
            adj.get(edge.from).push(edge.to);
          }
          const seen = new Set();
          const stack = [toId];
          while (stack.length) {
            const cur = stack.pop();
            if (cur === fromId) return true;
            if (seen.has(cur)) continue;
            seen.add(cur);
            for (const nxt of (adj.get(cur) || [])) stack.push(nxt);
          }
          return false;
        };
        let blockedMsg = wouldCreateCycle() ? "Circular dependency: connecting these nodes would create a loop." : "";
        if (!blockedMsg && toNode && toNode.kind === "action") {
          try {
            const cls = (state.nextCompat?.selected_node_id === fromId)
              ? state.nextCompat
              : await api("scenarios/classify-next", { scenario: state.scenario, selected_node_id: fromId });
            const compat = cls?.apps?.[toNode.app_id]?.[toNode.action_id];
            if (compat?.status === "incompatible") blockedMsg = compat.reason;
          } catch { /* fallback allow */ }
        } else if (toNode && toNode.kind === "blueprint") {
          try {
            const bpCls = (state.bpNextCompat?.selected_node_id === fromId)
              ? state.bpNextCompat
              : await api("blueprints/classify", { scenario: state.scenario, selected_node_id: fromId });
            const compat = bpCls?.blueprints?.[toNode.blueprint?.blueprint_id || ""];
            if (compat?.status === "incompatible") blockedMsg = compat.reason;
          } catch { /* fallback allow */ }
        }
        if (blockedMsg) {
          toast(`Blocked direct connection: ${blockedMsg}`, true);
        } else {
          snapshotHistory();
          const fromNode = state.scenario.nodes.find((x) => x.id === fromId);
          if (toNode && !toNode.device_id && fromNode?.device_id) {
            toNode.device_id = fromNode.device_id;
          }
          state.scenario.edges.push({ id: "e-" + Math.random().toString(36).slice(2, 7), from: fromId, to: toId, condition: "always" });
          playSound("interface", "connect");
        }
      }
      renderCanvas();
      void validateCurrentScenario(true);
      void refreshNextCompat();
      return;
    } else if (dragMode.type === "marquee") {
      const m = $("#marquee");
      const r = m.getBoundingClientRect();
      m.hidden = true;
      for (const el of $$(".ic-node")) {
        const nr = el.getBoundingClientRect();
        if (nr.right >= r.left && nr.left <= r.right && nr.bottom >= r.top && nr.top <= r.bottom) {
          state.selectedNodes.add(el.dataset.nodeId);
        }
      }
      renderCanvas();
    } else if (dragMode.type === "nodes" && !dragMode.snapshotted && dragMode.missingNodeId) {
      if (guardMatchingRunOverlayEdit("edit node inputs")) { dragMode = null; vp.classList.remove("ic-panning"); return; }
      const mField = dragMode.missingField ? `in:${dragMode.missingField}` : "";
      void openNodeConfig(dragMode.missingNodeId, { focusField: mField });
    } else if (dragMode.type === "nodes" && !dragMode.snapshotted && dragMode.execInspectNodeId) {
      const anchor = $(`[data-inspect-exec-node="${CSS.escape(dragMode.execInspectNodeId)}"]`) || dragMode.execAnchorEl;
      openExecNodePopover(dragMode.execInspectNodeId, anchor);
    } else if (dragMode.type === "nodes" && !dragMode.snapshotted && dragMode.fixNodeId) {
      if (guardMatchingRunOverlayEdit("modify node configuration")) { dragMode = null; vp.classList.remove("ic-panning"); return; }
      const fix = state.nodeFixes?.[dragMode.fixNodeId] || { kind: "configure_node", node_id: dragMode.fixNodeId };
      void applyFix(fix);
    } else if (dragMode.type === "nodes" && !dragMode.snapshotted && dragMode.quickDeviceId) {
      if (guardMatchingRunOverlayEdit("change device assignment")) { dragMode = null; vp.classList.remove("ic-panning"); return; }
      const el = $(`[data-quick-device="${CSS.escape(dragMode.quickDeviceId)}"]`);
      if (el) openQuickDevicePicker(dragMode.quickDeviceId, el);
    }
    vp.classList.remove("ic-panning");
    dragMode = null;
  });

  // Double-click box -> contextual configuration card; double-click empty canvas -> quick action search
  vp.addEventListener("dblclick", (e) => {
    if (e.target.closest(".ic-top-controls, .ic-run-overlay, .ic-exec-popover, [data-inspect-exec-node], .ic-sound-wrap, .ic-bottom-controls, .ic-popover, .ic-suggestion-bar, .ic-test-stepper, .ic-rec-panel, .ic-node-card, .ic-var-pop")) return;
    const bpToggle = e.target.closest("[data-bp-toggle]");
    if (bpToggle) {
      toggleBlueprintExpanded(bpToggle.dataset.bpToggle);
      return;
    }
    const bpRepPick = e.target.closest("[data-bp-rep-pick]");
    if (bpRepPick) {
      state.bpActiveRep = {
        ...(state.bpActiveRep || {}),
        [bpRepPick.dataset.bpRepPick]: Number(bpRepPick.dataset.bpRep || 1),
      };
      renderCanvas();
      return;
    }
    const bpUpgrade = e.target.closest("[data-bp-upgrade]");
    if (bpUpgrade) {
      if (guardMatchingRunOverlayEdit("upgrade blueprint")) return;
      void openBlueprintDiffModal(bpUpgrade.dataset.bpUpgrade);
      return;
    }
    const bpStepFix = e.target.closest("[data-fix-bp-step]");
    if (bpStepFix) {
      if (guardMatchingRunOverlayEdit("modify blueprint step")) return;
      try {
        const fx = JSON.parse(bpStepFix.dataset.fixBpStep || "{}");
        if (fx?.kind) void applyFix(fx);
      } catch { /* ignore */ }
      return;
    }

    const nodeEl = e.target.closest(".ic-node");
    if (nodeEl) {
      if (isMatchingRunOverlayActive()) {
        if (state.activeRun?.nodes?.[nodeEl.dataset.nodeId]) {
          openExecNodePopover(nodeEl.dataset.nodeId, nodeEl);
        } else {
          void guardMatchingRunOverlayEdit("edit node configuration");
        }
      } else {
        void openNodeConfig(nodeEl.dataset.nodeId);
      }
    } else {
      if (guardMatchingRunOverlayEdit("add action")) return;
      openQuickSearch(e.clientX, e.clientY);
    }
  });

  // Quick-add search & quick device picker handlers
  $("#quick-search-input")?.addEventListener("input", renderQuickSearchList);
  $("#quick-search-input")?.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      e.stopPropagation();
      $("#quick-search-pop").hidden = true;
    } else if (e.key === "Enter") {
      const first = $("#quick-search-list [data-qs-action]");
      if (first) first.click();
    }
  });
  $("#quick-search-list")?.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-qs-action]");
    if (!btn) return;
    if (guardMatchingRunOverlayEdit("add action")) return;
    const pt = quickSearchAnchor || { x: 200, y: 200 };
    $("#quick-search-pop").hidden = true;
    spawnActionNode(btn.dataset.qsApp, btn.dataset.qsAction, pt.x - 75, pt.y - 20);
  });
  $("#quick-device-pop")?.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-qd-pick]");
    if (!btn || !quickDeviceNodeId) return;
    if (guardMatchingRunOverlayEdit("change device assignment")) return;
    const node = state.scenario.nodes.find((n) => n.id === quickDeviceNodeId);
    if (node) {
      snapshotHistory();
      node.device_id = btn.dataset.qdPick;
    }
    $("#quick-device-pop").hidden = true;
    quickDeviceNodeId = "";
    renderCanvas();
    void validateCurrentScenario(true);
    void refreshNextCompat();
  });

  // Wheel Zoom
  vp.addEventListener("wheel", (e) => {
    if (e.target.closest(".ic-node-card, .ic-var-pop, .ic-popover, .ic-exec-popover")) return;
    e.preventDefault();
    const factor = e.deltaY < 0 ? 1.1 : 0.9;
    const nextZoom = Math.min(2.0, Math.max(0.35, state.zoom * factor));
    const rect = vp.getBoundingClientRect();
    const cx = e.clientX - rect.left;
    const cy = e.clientY - rect.top;
    state.panX = cx - ((cx - state.panX) / state.zoom) * nextZoom;
    state.panY = cy - ((cy - state.panY) / state.zoom) * nextZoom;
    state.zoom = nextZoom;
    renderCanvas();
  }, { passive: false });

  window.addEventListener("resize", () => {
    positionRunOverlayPill();
    if (state.execPopoverNodeId && !$("#exec-node-popover")?.hidden) {
      positionExecNodePopover(null, state.execPopoverNodeId);
    }
  });

  window.addEventListener("beforeunload", (e) => {
    const hasUnsavedDev = Boolean($("#device-config-modal")?.open) && devModal.mode === "device" && devModal.dirty;
    if (isScenarioDirty() || isNodeCardDirty() || hasUnsavedDev) {
      e.preventDefault();
      e.returnValue = "";
    }
  });

  // Keyboard shortcuts
  window.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && !e.altKey && e.key.toLowerCase() === "s") {
      e.preventDefault();
      if ($("#device-config-modal")?.open) {
        if (devModal.mode === "device" && devModal.dirty) void saveDeviceModalProfile(false);
        return;
      }
      if ($("#aux-dialog")?.open || $("#export-run-dialog")?.open || $("#picker-dialog")?.open) return;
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
      const execPop = $("#exec-node-popover");
      if (execPop && !execPop.hidden) {
        closeExecNodePopover();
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
          quickDeviceNodeId = "";
          return ret && ret.isConnected ? ret : null;
        },
        "quick-search-pop": () => null,
        "sound-popover": () => $("#sound-btn"),
        "device-popover": () => $("#device-pill"),
        "load-popover": () => $("#load-btn"),
        "run-mode-popover": () => $("#run-mode-btn"),
        "more-popover": () => $("#more-btn"),
        "rec-start-pop": () => $("#rec-record-btn"),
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
        state.recPanelOpen = false;
        recPanel.hidden = true;
        syncRecordingChrome();
        return;
      }
    }
    if (($("#node-card") && !$("#node-card").hidden) || $("#aux-dialog").open || $("#export-run-dialog")?.open || $("#picker-dialog")?.open || $("#device-config-modal")?.open || e.target.matches("input,textarea,select")) return;
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") {
      e.preventDefault();
      if (e.shiftKey) redo(); else undo();
    } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "y") {
      e.preventDefault(); redo();
    } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "d") {
      e.preventDefault(); duplicateSelected();
    } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "g") {
      e.preventDefault(); groupSelected();
    } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "a") {
      e.preventDefault();
      state.selectedNodes = new Set(state.scenario.nodes.map((n) => n.id));
      renderCanvas();
    } else if (e.key === "Delete" || e.key === "Backspace") {
      deleteSelected();
    }
  });

  // Topbar & Bottom Controls
  $("#device-pill").addEventListener("click", () => {
    const pop = $("#device-popover");
    const willOpen = pop.hidden;
    closePopovers(willOpen ? "device-popover" : "");
    pop.hidden = !willOpen;
    $("#device-pill").setAttribute("aria-expanded", String(!pop.hidden));
    if (willOpen) void refreshDevicesAndReconciliations();
  });
  $("#device-popover-close")?.addEventListener("click", () => {
    $("#device-popover").hidden = true;
    $("#device-pill").setAttribute("aria-expanded", "false");
  });
  $("#manage-personas-btn")?.addEventListener("click", () => {
    $("#device-popover").hidden = true;
    $("#device-pill").setAttribute("aria-expanded", "false");
    void openPersonasManagerModal("");
  });
  $("#popover-register-device-btn")?.addEventListener("click", () => {
    $("#device-popover").hidden = true;
    $("#device-pill").setAttribute("aria-expanded", "false");
    openRegisterDeviceModal("");
  });
  $("#device-popover")?.addEventListener("click", async (e) => {
    const cfgBtn = e.target.closest("[data-configure-device]");
    if (cfgBtn) {
      e.stopPropagation();
      $("#device-popover").hidden = true;
      $("#device-pill").setAttribute("aria-expanded", "false");
      await openDeviceConfigModal(cfgBtn.dataset.configureDevice, "overview");
      return;
    }
    const recAssoc = e.target.closest("[data-rec-associate]");
    if (recAssoc) {
      e.stopPropagation();
      await resolveReconciliationFromUi(recAssoc.dataset.recAssociate, "associate", recAssoc.dataset.recScope || "pop");
      return;
    }
    const recNew = e.target.closest("[data-rec-new]");
    if (recNew) {
      e.stopPropagation();
      await resolveReconciliationFromUi(recNew.dataset.recNew, "new_device", recNew.dataset.recScope || "pop");
      return;
    }
    const pickBtn = e.target.closest("[data-pick-device]");
    if (pickBtn) {
      state.defaultDeviceId = pickBtn.dataset.pickDevice;
      $("#device-popover").hidden = true;
      $("#device-pill").setAttribute("aria-expanded", "false");
      renderDeviceControl();
    }
  });
  $("#discover-btn").addEventListener("click", async () => {
    if (state.config?.preview) {
      toast("Preview mode uses synthetic phones; live ADB discovery is disabled.", true);
      return;
    }
    try {
      state.devices = await api("discover", {});
      await refreshDevicesAndReconciliations();
      toast(`Discovered ${state.devices.filter((d) => d.state === "device").length} connected phone(s).`);
    } catch (err) { toast(err.message, true); }
  });

  $("#scenario-name").addEventListener("input", (e) => {
    state.scenario.name = e.target.value;
    syncDirtyIndicator();
    scheduleValidation(250);
    if (state.activeRun) renderCanvas();
  });
  $("#new-scenario-btn")?.addEventListener("click", () => {
    confirmUnsavedScenarioChanges(resetToBlankScenario);
  });
  $("#save-btn").addEventListener("click", () => void saveCurrentScenario().catch((err) => toast(err.message, true)));
  $("#load-btn").addEventListener("click", openLoadPopover);
  $("#new-canvas-btn").addEventListener("click", () => {
    $("#load-popover").hidden = true;
    confirmUnsavedScenarioChanges(resetToBlankScenario);
  });
  $("#load-list").addEventListener("click", (e) => {
    const scnBtn = e.target.closest("[data-load-scenario]");
    const tplBtn = e.target.closest("[data-load-template]");
    if (!scnBtn && !tplBtn) return;
    const route = scnBtn
      ? `scenarios/${encodeURIComponent(scnBtn.dataset.loadScenario)}`
      : `scenarios/from-template/${encodeURIComponent(tplBtn.dataset.loadTemplate)}`;
    $("#load-popover").hidden = true;
    confirmUnsavedScenarioChanges(async () => {
      try {
        applyLoadedScenario(await api(route));
      } catch (err) { toast(err.message, true); }
    });
  });

  $("#run-overlay-pill")?.addEventListener("click", (e) => {
    if (e.target.closest("#run-overlay-inspect-btn")) {
      void openRunHistory();
    } else if (e.target.closest("#run-overlay-stop-btn")) {
      $("#cancel-btn")?.click();
    } else if (e.target.closest("#run-overlay-edit-btn") || e.target.closest("#run-overlay-close-btn")) {
      dismissExecutionOverlay();
    }
  });

  $("#status-pill").addEventListener("click", () => {
    if (state.activeRun && ["running", "cancelling"].includes(state.activeRun.state)) {
      void openRunHistory();
      return;
    }
    if (state.lastValidation) showValidationDialog(state.lastValidation);
    else void validateCurrentScenario(false).catch((err) => toast(err.message, true));
  });
  $("#run-btn").addEventListener("click", () => void runScenario().catch((err) => toast(err.message, true)));
  $("#run-mode-btn").addEventListener("click", () => {
    const pop = $("#run-mode-popover");
    const willOpen = pop.hidden;
    closePopovers(willOpen ? "run-mode-popover" : "");
    pop.hidden = !willOpen;
    $("#run-mode-btn").setAttribute("aria-expanded", String(!pop.hidden));
  });
  $("#run-repeat-count")?.addEventListener("input", (e) => {
    state.repeatIterations = Math.max(2, Math.min(50, Number(e.target.value || 3)));
    renderRunModeControl();
  });
  $("#run-mode-popover")?.addEventListener("click", (e) => {
    const pick = e.target.closest("[data-run-mode]");
    if (!pick) return;
    state.runMode = pick.dataset.runMode;
    $("#run-mode-popover").hidden = true;
    renderRunModeControl();
    void runScenario().catch((err) => toast(err.message, true));
  });
  $("#suggestion-bar").addEventListener("click", (e) => {
    if (e.target.id === "apply-suggestion-btn") {
      const sug = JSON.parse($("#suggestion-bar").dataset.suggestion || "{}");
      if (sug.insert_action_id) insertSuggestedIntermediate(sug);
    }
  });
  $("#test-stepper").addEventListener("click", async (e) => {
    const t = state.activeTest;
    if (!t) return;
    try {
      if (e.target.id === "test-step-btn") {
        state.activeTest = { ...t, status: "in_progress" };
        renderCanvas();
        state.activeTest = await api(`scenario-tests/${encodeURIComponent(t.id)}/step`, {});
        renderCanvas();
        const st = state.activeTest?.status;
        const stepResults = state.activeTest?.step_results || [];
        const lastStep = stepResults[stepResults.length - 1];
        const anyInconc = stepResults.some((r) => r?.status === "inconclusive");
        const anyFailed = stepResults.some((r) => r?.status === "failed");
        if (st === "aborted") playSound("execution", "stop");
        else if (st === "failed" || lastStep?.status === "failed" || anyFailed) playSound("alerts", "error");
        else if (st === "needs_review" || lastStep?.status === "inconclusive" || (st === "passed" && anyInconc)) playSound("execution", "review");
        else if (st === "passed") playSound("execution", "complete");
        else playSound("execution", "step");
        if (st && st !== "paused" && st !== "in_progress") void refreshRunsSummaryBadge();
      } else if (e.target.id === "test-abort-btn") {
        state.activeTest = await api(`scenario-tests/${encodeURIComponent(t.id)}/abort`, {});
        playSound("execution", "stop");
        renderCanvas();
        void refreshRunsSummaryBadge();
      } else if (e.target.id === "test-inspect-btn") {
        openStepInspectDialog();
      } else if (e.target.id === "test-close-btn") {
        state.activeTest = null;
        renderCanvas();
      }
    } catch (err) {
      state.activeTest = await api(`scenario-tests/${encodeURIComponent(t.id)}`).catch(() => t);
      renderCanvas();
      toast(err.message, true);
    }
  });
  $("#compat-stop-btn").addEventListener("click", async () => {
    if (!state.activeCompatibilityId) return;
    try {
      const batch = await api("compatibility-runs/" + encodeURIComponent(state.activeCompatibilityId) + "/cancel", {});
      playSound("execution", "stop");
      toast("Compatibility stop acknowledged. In-flight activity may require review.");
      if (!["running", "cancelling"].includes(batch.state)) {
        state.activeCompatibilityId = "";
        $("#compat-stop-btn").hidden = true;
      }
    } catch (err) { toast(err.message, true); }
  });
  $("#cancel-btn").addEventListener("click", async () => {
    if (!state.activeRunId) return;
    try {
      state.activeRun = await api(`scenario-runs/${encodeURIComponent(state.activeRunId)}/cancel`, {});
      playSound("execution", "stop");
      toast("Stop acknowledged. In-flight activity may require review.");
    } catch (err) {
      toast(err.message, true);
    }
  });
  $("#logs-btn").addEventListener("click", () => void openRunHistory());
  $("#runs-btn")?.addEventListener("click", () => void openRunsHistoryModal());

  $("#zoom-in-btn").addEventListener("click", () => { state.zoom = Math.min(2.0, state.zoom * 1.15); renderCanvas(); });
  $("#zoom-out-btn").addEventListener("click", () => { state.zoom = Math.max(0.35, state.zoom / 1.15); renderCanvas(); });
  $("#zoom-reset-btn").addEventListener("click", () => { state.zoom = 1; state.panX = 0; state.panY = 0; renderCanvas(); });
  $("#density-control")?.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-density]");
    if (!btn) return;
    state.nodeDensity = btn.dataset.density || "detailed";
    renderCanvas();
  });
  $("#arrange-btn").addEventListener("click", autoArrange);
  $("#undo-btn").addEventListener("click", undo);
  $("#redo-btn").addEventListener("click", redo);
  $("#clear-btn").addEventListener("click", () => {
    if (!state.scenario.nodes.length) return;
    if (guardMatchingRunOverlayEdit("clear the canvas")) return;
    const dlg = $("#aux-dialog");
    const body = $("#aux-dialog-body");
    if (!dlg || !body) return;
    dlg.classList.remove("ic-dialog-wide", "ic-dialog-wide-bp", "ic-dialog-wide-exec", "ic-dialog-wide-runs");
    body.dataset.runInspector = "";
    const count = state.scenario.nodes.length;
    $("#aux-dialog-title").textContent = "Clear canvas?";
    body.innerHTML = `
      <p>Remove all <strong>${count}</strong> action${count === 1 ? "" : "s"} and connections from the current canvas draft?</p>
      <p class="ic-muted">Saved scenarios, historical execution records, and captured evidence are not affected. You can restore this draft with Undo (Ctrl+Z).</p>
      <div class="ic-dialog-actions">
        <button type="button" id="clear-cancel-btn" class="ic-pill">Cancel</button>
        <button type="button" id="clear-confirm-btn" class="ic-pill ic-pill-danger">Clear canvas</button>
      </div>
    `;
    dlg._onCancelCallback = null;
    if (!dlg.open) dlg.showModal();
    $("#clear-cancel-btn").onclick = () => dlg.close();
    $("#clear-confirm-btn").onclick = () => {
      dlg.close();
      snapshotHistory();
      state.scenario.nodes = [];
      state.scenario.edges = [];
      state.scenario.groups = [];
      state.selectedNodes.clear();
      closeNodeCard();
      closeExecNodePopover();
      state.lastValidation = null;
      state.nextCompat = null;
      state.nodeIssues = {};
      state.nodeFixes = {};
      renderInventory();
      renderCanvas();
      toast("Cleared canvas. Use Undo (Ctrl+Z) to restore.");
    };
    $("#clear-cancel-btn")?.focus();
  });
  $("#more-btn").addEventListener("click", () => {
    const pop = $("#more-popover");
    const willOpen = pop.hidden;
    closePopovers(willOpen ? "more-popover" : "");
    pop.hidden = !willOpen;
    $("#more-btn").setAttribute("aria-expanded", String(!pop.hidden));
  });
  $("#defaults-btn").addEventListener("click", () => { $("#more-popover").hidden = true; void openDefaultsModal(); });
  $("#dup-btn").addEventListener("click", () => { $("#more-popover").hidden = true; duplicateSelected(); });
  $("#group-btn").addEventListener("click", () => { $("#more-popover").hidden = true; groupSelected(); });
  $("#ext-btn").addEventListener("click", () => { $("#more-popover").hidden = true; openEvolutionModal(); });
  $("#about-btn")?.addEventListener("click", () => { $("#more-popover").hidden = true; openAboutModal(); });
  $("#export-py-btn").addEventListener("click", async () => {
    $("#more-popover").hidden = true;
    try {
      const saved = await saveCurrentScenario();
      window.location.href = `/api/scenarios/${encodeURIComponent(saved.id)}/script.py`;
    } catch (err) { toast(err.message, true); }
  });
  $("#export-json-btn").addEventListener("click", () => {
    $("#more-popover").hidden = true;
    const blob = new Blob([JSON.stringify(state.scenario, null, 2)], { type: "application/json" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `${state.scenario.name.replace(/[^a-z0-9_-]/gi, "_")}.json`;
    a.click();
  });
  $("#export-portable-btn")?.addEventListener("click", async () => {
    $("#more-popover").hidden = true;
    try {
      const res = await api("scenarios/export-portable", { scenario: state.scenario });
      const jsonTxt = JSON.stringify(res, null, 2);
      const rolesHtml = (res.roles || []).length
        ? (res.roles || []).map((r) => `<span class="ic-dev-badge">${esc(r.role_id)}: ${esc(r.label)} (${esc(r.platform)})</span>`).join(" ")
        : `<span class="ic-muted">No device roles referenced.</span>`;
      $("#aux-dialog-title").textContent = "Export portable scenario (roles)";
      $("#aux-dialog-body").innerHTML = `
        <p class="ic-muted">Abstracted local device IDs, hardware serials, account identifiers, and recipient PII (${(res.redacted_fields || []).length} field(s) stripped).</p>
        <div class="ic-field"><label>Abstract device roles</label><div style="display:flex;flex-wrap:wrap;gap:5px;">${rolesHtml}</div></div>
        <div class="ic-field"><label>Portable JSON</label><textarea id="port-exp-json" class="ic-bp-string-box" rows="8" readonly>${esc(jsonTxt)}</textarea></div>
        <div class="ic-dialog-actions">
          <button type="button" id="port-exp-copy-btn" class="ic-pill">Copy JSON</button>
          <button type="button" id="port-exp-dl-btn" class="ic-pill ic-pill-run">Download .portable.json</button>
        </div>
      `;
      $("#aux-dialog").showModal();
      $("#port-exp-copy-btn").onclick = async () => {
        try { await navigator.clipboard.writeText(jsonTxt); } catch { /* ignore */ }
        toast("Copied portable scenario JSON.");
      };
      $("#port-exp-dl-btn").onclick = () => {
        const blob = new Blob([jsonTxt], { type: "application/json" });
        const a = document.createElement("a");
        a.href = URL.createObjectURL(blob);
        a.download = `${(state.scenario.name || "scenario").replace(/[^a-z0-9_-]/gi, "_")}.portable.json`;
        a.click();
      };
    } catch (err) { toast(err.message, true); }
  });
  $("#import-portable-btn")?.addEventListener("click", () => {
    $("#more-popover").hidden = true;
    $("#aux-dialog-title").textContent = "Import portable scenario";
    $("#aux-dialog-body").innerHTML = `
      <p class="ic-muted">Paste or load a portable role-based scenario JSON. Local device roles are never guessed silently.</p>
      <div class="ic-field"><label>Portable JSON payload</label><textarea id="port-imp-json" class="ic-bp-string-box" rows="6" placeholder='{ "portable": true, "roles": [...], "scenario": {...} }'></textarea></div>
      <div class="ic-field"><label>Or load .json file</label><input id="port-imp-file" type="file" accept=".json,application/json"></div>
      <div id="port-imp-preview"></div>
      <div class="ic-dialog-actions">
        <button type="button" id="port-imp-check-btn" class="ic-pill ic-pill-run">Inspect &amp; map roles</button>
      </div>
    `;
    $("#aux-dialog").showModal();
    $("#port-imp-file").onchange = async (ev) => {
      const f = ev.target.files?.[0];
      if (f) $("#port-imp-json").value = await f.text();
    };
    const runPortableImportCheck = async (roleBindings = null, commitToCanvas = false) => {
      const raw = String($("#port-imp-json")?.value || "").trim();
      if (!raw) { toast("Paste or load portable scenario JSON first.", true); return; }
      let payload;
      try { payload = JSON.parse(raw); } catch (err) { toast(`Invalid JSON: ${err.message}`, true); return; }
      try {
        const res = await api("scenarios/import-portable", { payload, role_bindings: roleBindings, save: false });
        if (commitToCanvas) {
          confirmUnsavedScenarioChanges(() => {
            snapshotHistory();
            state.scenario = res.scenario;
            state.selectedNodes.clear();
            state.selectedEdgeId = "";
            state.activeRun = null;
            state.activeRunId = "";
            state.lastRunId = "";
            state.activeTest = null;
            closeExecNodePopover();
            $("#aux-dialog").close();
            renderCanvas();
            void validateCurrentScenario(true);
            toast(res.ready_to_run
              ? `Imported portable scenario '${res.scenario.name}'.`
              : `Imported '${res.scenario.name}' with unresolved role/account items to complete.`);
          });
          return;
        }
        const devOpts = `<option value="">Select local device…</option>` +
          state.devices.map((d) => `<option value="${esc(d.id)}">${esc(d.alias)} (${esc(d.state === "device" ? "online" : "offline")})</option>`).join("");
        const rolesArr = res.unresolved_roles || [];
        const acctsArr = res.unresolved_accounts || [];
        const paramsArr = res.unresolved_parameters || [];
        const allRoles = (payload.roles || []).length ? payload.roles : rolesArr;
        const roleHtml = allRoles.length
          ? `<div class="ic-dev-section-card"><div class="ic-dev-section-head"><h3>Role bindings</h3><span class="ic-dev-badge ${rolesArr.length ? "ic-dev-badge-warn" : "ic-dev-badge-online"}">${rolesArr.length ? `${rolesArr.length} unresolved` : "All mapped"}</span></div>` +
              allRoles.map((r) => {
                const rid = r.role_id || r;
                const curVal = roleBindings?.[rid] || "";
                return `<div class="ic-field"><label>${esc(r.label || rid)} (<code>${esc(rid)}</code>)</label>` +
                  `<select data-port-role-bind="${esc(rid)}">${devOpts.replace(`value="${esc(curVal)}"`, `value="${esc(curVal)}" selected`)}</select></div>`;
              }).join("") +
            `</div>`
          : "";
        const warnHtml = (acctsArr.length || paramsArr.length)
          ? `<div class="ic-reconcile-banner">` +
              (acctsArr.length ? `<div><strong>Unresolved accounts (${acctsArr.length}):</strong> ${acctsArr.map((a) => `${esc(a.label)} (${esc(a.app_id)})`).join(", ")}</div>` : "") +
              (paramsArr.length ? `<div><strong>Unresolved parameters (${paramsArr.length}):</strong> ${paramsArr.map((p) => `${esc(p.label)}.${esc(p.field)}`).join(", ")}</div>` : "") +
            `</div>`
          : `<div class="ic-dev-notice">All roles, accounts, and required parameters resolved cleanly.</div>`;
        $("#port-imp-preview").innerHTML = roleHtml + warnHtml +
          `<div class="ic-dialog-actions" style="margin-top:8px;">` +
            `<button type="button" id="port-imp-recheck-btn" class="ic-pill">Re-check mappings</button>` +
            `<button type="button" id="port-imp-apply-btn" class="ic-pill ic-pill-run">Import to canvas</button>` +
          `</div>`;
        const collectBindings = () => {
          const out = {};
          for (const sel of $$("[data-port-role-bind]", $("#port-imp-preview"))) {
            if (sel.value) out[sel.dataset.portRoleBind] = sel.value;
          }
          return out;
        };
        $("#port-imp-recheck-btn").onclick = () => void runPortableImportCheck(collectBindings(), false);
        $("#port-imp-apply-btn").onclick = () => void runPortableImportCheck(collectBindings(), true);
      } catch (err) { toast(err.message, true); }
    };
    $("#port-imp-check-btn").onclick = () => void runPortableImportCheck(null, false);
  });

  // Node config form submit, exception overrides, Magic Variable picker & header menu
  $("#node-card-close")?.addEventListener("click", () => requestCloseNodeCard(null, { restoreFocus: true }));
  $("#node-card-more")?.addEventListener("click", (e) => {
    const nid = $("#node-config-form")?.dataset.nodeId;
    if (nid) openCardMoreMenu(e.currentTarget, nid);
  });
  $("#aux-dialog-close").addEventListener("click", () => {
    $("#aux-dialog")?.classList.remove("ic-dialog-wide-exec", "ic-dialog-wide-runs");
    state.inspViewLogs = false;
    const dlg = $("#aux-dialog");
    const cb = dlg?._onCancelCallback;
    if (dlg) dlg._onCancelCallback = null;
    dlg?.close();
    if (typeof cb === "function") cb();
  });
  $("#aux-dialog")?.addEventListener("cancel", (e) => {
    const dlg = $("#aux-dialog");
    const cb = dlg?._onCancelCallback;
    if (dlg) dlg._onCancelCallback = null;
    if (typeof cb === "function") {
      e.preventDefault();
      dlg.close();
      cb();
    }
  });
  $("#aux-dialog")?.addEventListener("close", () => {
    $("#aux-dialog")?.classList.remove("ic-dialog-wide-exec", "ic-dialog-wide-runs");
    state.inspViewLogs = false;
  });
  $("#export-dialog-close")?.addEventListener("click", () => {
    $("#export-run-dialog")?.close();
  });
  $("#node-config-form").addEventListener("submit", (e) => {
    e.preventDefault();
    const form = e.target;
    const nid = form.dataset.nodeId;
    const node = state.scenario.nodes.find((n) => n.id === nid);
    if (!node) return;
    const errBox = $("#node-form-error");
    if (errBox) { errBox.hidden = true; errBox.innerHTML = ""; }
    for (const el of $$(".ic-field-error", form)) el.classList.remove("ic-field-error");

    const showFormError = (fieldName, msg, fixBtnHtml = "") => {
      delete form._afterApplyCallback;
      delete form._restoreFocusOnApply;
      if (fieldName) {
        const wrap = $(`[data-field-wrap="${CSS.escape(fieldName)}"]`, form);
        wrap?.classList.add("ic-field-error");
        const inp = $(`[name="${CSS.escape(fieldName)}"]`, form);
        if (inp) {
          const badge = wrap ? $(".ic-sc-var-badge", wrap) : null;
          if (badge) badge.hidden = true;
          inp.hidden = false;
          inp.focus();
        }
      }
      if (errBox) {
        errBox.innerHTML = `<span>${esc(msg)}</span>${fixBtnHtml}`;
        errBox.hidden = false;
      }
      playSound("alerts", "error");
    };

    const validateScalarBoundsAndChoice = (fieldKey, fdef, lbl, val, extraMeta = {}) => {
      const fkind = fdef?.kind || "text";
      const choices = extraMeta.choices ?? ((Array.isArray(fdef?.choices) && fdef.choices.length ? fdef.choices : fdef?.presentation?.choices) || []);
      const min = extraMeta.minimum !== undefined ? extraMeta.minimum : fdef?.minimum;
      const max = extraMeta.maximum !== undefined ? extraMeta.maximum : fdef?.maximum;
      if (fkind === "choice" || choices.length > 0) {
        const allowed = choices.map((c) => String(c.value)).filter(Boolean);
        if (allowed.length && !allowed.includes(val)) {
          const optLabels = choices.map((c) => `${c.label} (${c.value})`).join(", ");
          showFormError(fieldKey, `${lbl}: Choose one of: ${optLabels}.`);
          return false;
        }
      } else if (fkind === "integer") {
        if (!/^-?\d+$/.test(val)) {
          showFormError(fieldKey, `${lbl}: Enter a whole number or {{variable}}.`);
          return false;
        }
        const num = Number(val);
        if (min !== undefined && min !== null && max !== undefined && max !== null) {
          if (num < min || num > max) {
            showFormError(fieldKey, `${lbl}: Enter a whole number between ${min} and ${max}.`);
            return false;
          }
        } else if (min !== undefined && min !== null && num < min) {
          showFormError(fieldKey, `${lbl}: Enter a whole number of at least ${min}.`);
          return false;
        } else if (max !== undefined && max !== null && num > max) {
          showFormError(fieldKey, `${lbl}: Enter a whole number of at most ${max}.`);
          return false;
        }
      } else if (fkind === "number") {
        if (!/^-?(?:\d+\.?\d*|\.\d+)$/.test(val) || !Number.isFinite(Number(val))) {
          showFormError(fieldKey, `${lbl}: Enter a valid number (e.g. 1.5 or -0.12) or {{variable}}.`);
          return false;
        }
        const num = Number(val);
        if (min !== undefined && min !== null && max !== undefined && max !== null) {
          if (num < min || num > max) {
            showFormError(fieldKey, `${lbl}: Enter a value between ${min} and ${max}.`);
            return false;
          }
        } else if (min !== undefined && min !== null && num < min) {
          showFormError(fieldKey, `${lbl}: Enter a value of at least ${min}.`);
          return false;
        } else if (max !== undefined && max !== null && num > max) {
          showFormError(fieldKey, `${lbl}: Enter a value of at most ${max}.`);
          return false;
        }
      }
      return true;
    };

    if (node.kind === "blueprint") {
      const fdBp = new FormData(form);
      const bpCfg = node.blueprint || {};
      const snap = bpCfg.pinned_snapshot || {};
      const newRoles = { ...(bpCfg.role_bindings || {}) };
      for (const [k, raw] of fdBp.entries()) {
        if (k.startsWith("bp_role:")) newRoles[k.slice(8)] = String(raw || "");
      }
      const newParams = {};
      const paramDefs = Object.fromEntries((snap.exposed_params || []).map((p) => [p.name, p]));
      for (const [k, raw] of fdBp.entries()) {
        if (!k.startsWith("bp_param:")) continue;
        const pname = k.slice(9);
        const val = String(raw || "").trim();
        const pdef = paramDefs[pname];
        const pLabel = pdef?.presentation?.display_name || pdef?.label || pname;
        const hasVar = /\{\{[a-zA-Z0-9_.-]+\}\}/.test(val);
        if (val !== "" && pdef && !hasVar) {
          if (pdef.kind === "url") {
            const cand = (!val.includes("://") && !/\s/.test(val)) ? `https://${val}` : val;
            try {
              const u = new URL(cand);
              if (!["http:", "https:"].includes(u.protocol) || !u.hostname) throw new Error("bad");
              newParams[pname] = cand;
            } catch {
              showFormError(k, `${pLabel}: Enter a valid HTTP(S) URL or {{variable}}.`);
              return;
            }
          } else {
            const extraMeta = getBlueprintParamMeta(pdef, snap);
            if (!validateScalarBoundsAndChoice(k, pdef, pLabel, val, extraMeta)) return;
            if (pdef.kind === "json") {
              try {
                JSON.parse(val);
              } catch {
                showFormError(k, `${pLabel}: Enter valid JSON.`);
                return;
              }
            }
            newParams[pname] = val;
          }
        } else {
          newParams[pname] = val;
        }
      }
      const removedUnavail = form._removedUnavailable || new Set();
      const prevBpParams = bpCfg.param_values || {};
      const exposedParamNames = new Set((snap?.exposed_params || []).map((p) => p.name));
      const preservedBpParams = {};
      for (const [pk, pv] of Object.entries(prevBpParams)) {
        if (!exposedParamNames.has(pk) && !removedUnavail.has(`bp_param:${pk}`) && pv !== undefined) {
          preservedBpParams[pk] = _clonePreservedValue(pv);
        }
      }
      snapshotHistory();
      bpCfg.role_bindings = newRoles;
      bpCfg.param_values = { ...preservedBpParams, ...newParams };
      bpCfg.repetitions = Math.max(1, Math.min(50, Number(fdBp.get("bp_reps") || 1) || 1));
      bpCfg.delay_between_ms = Math.max(0, Number(fdBp.get("bp_delay_ms") || 0) || 0);
      node.blueprint = bpCfg;
      node.device_id = Object.values(newRoles)[0] || "";
      const def = state.scenario.defaults || {};
      const reqVerChecked = fdBp.get("bp_require_ver") === "on";
      const onFailVal = String(fdBp.get("on_failure") || def.on_failure || "stop");
      const newOvrs = [];
      if (reqVerChecked !== Boolean(def.require_app_version ?? true)) newOvrs.push("require_app_version");
      if (onFailVal !== String(def.on_failure || "stop")) newOvrs.push("on_failure");
      node.overrides = newOvrs;
      node.preconditions = { ...(node.preconditions || {}), require_app_version: reqVerChecked };
      node.on_failure = onFailVal;
      state.lastValidation = null;
      state.nodeIssues = {};
      state.nodeFixes = {};
      const afterApply = form._afterApplyCallback;
      const restoreFoc = Boolean(form._restoreFocusOnApply);
      closeNodeCard({ restoreFocus: restoreFoc && typeof afterApply !== "function" });
      renderCanvas();
      void validateCurrentScenario(true);
      void refreshNextCompat();
      if (typeof afterApply === "function") afterApply();
      return;
    }

    const app = state.apps[node.app_id];
    const act = app?.actions.find((a) => a.id === node.action_id);
    const fieldMap = Object.fromEntries((act?.fields || []).map((f) => [f.name, f]));
    const active = form._activeOverrides || new Set();
    const fd = new FormData(form);

    const removedUnavail = form._removedUnavailable || new Set();
    const preservedInputs = {};
    for (const [k, v] of Object.entries(node.inputs || {})) {
      if (!Object.prototype.hasOwnProperty.call(fieldMap, k) && !removedUnavail.has(`in:${k}`) && v !== undefined) {
        preservedInputs[k] = _clonePreservedValue(v);
      }
    }
    const parsedInputs = { ...preservedInputs };
    for (const [k, raw] of fd.entries()) {
      if (!k.startsWith("in:")) continue;
      const fname = k.slice(3);
      const val = String(raw).trim();
      if (val === "") continue;
      const fdef = fieldMap[fname];
      const defDisp = fdef?.presentation?.default_display ?? "";
      const isAdvParam = !fdef?.required && fdef?.presentation?.placement === "advanced";
      if (isAdvParam && !active.has(k)) continue;
      const wasExplicit = Object.prototype.hasOwnProperty.call(node.inputs || {}, fname);
      if (!fdef?.required && !wasExplicit && !active.has(k) && defDisp !== "" && val === defDisp) {
        continue;
      }
      const inheritedSrc = form._resolvedContext?.sources?.[`in:${fname}`];
      const inheritedVal = String(form._resolvedContext?.inputs?.[fname] ?? "");
      const fromProfile = inheritedSrc && ["app_profile", "device_profile"].includes(inheritedSrc.source);
      if (!wasExplicit && fromProfile && val === inheritedVal) continue;
      const hasVar = /\{\{[a-zA-Z0-9_.-]+\}\}/.test(val);
      if (fdef && !hasVar) {
        const fLabel = fdef.presentation?.display_name || fdef.label || fname;
        if (fdef.kind === "url") {
          const cand = (!val.includes("://") && !/^(javascript|data|file|ftp|mailto|tel|about|intent|content):/i.test(val) && !/\s/.test(val))
            ? `https://${val}`
            : val;
          try {
            const u = new URL(cand);
            const host = u.hostname || "";
            if (!["http:", "https:"].includes(u.protocol) || !host || (!host.includes(".") && host !== "localhost" && !host.includes(":")) || u.username || u.password) {
              throw new Error("bad url");
            }
            const inpEl = $(`[name="in:${CSS.escape(fname)}"]`, form);
            if (inpEl) inpEl.value = cand;
            parsedInputs[fname] = cand;
            continue;
          } catch {
            showFormError(k, `${fLabel}: Enter an HTTP(S) URL without credentials (e.g. https://example.com or www.google.com).`);
            return;
          }
        } else if (fdef.kind === "json") {
          try {
            JSON.parse(val);
          } catch {
            showFormError(
              k,
              `${fLabel}: Enter valid JSON (e.g. ["item1"]).`,
              `<button type="button" class="ic-btn-xs" data-json-fix="${esc(fname)}">Format as JSON array</button>`,
            );
            return;
          }
        } else if (!validateScalarBoundsAndChoice(k, fdef, fLabel, val)) {
          return;
        }
      }
      parsedInputs[fname] = val;
    }

    if (active.has("assertions")) {
      const assertCheck = String(fd.get("check") || "manual");
      const assertTarget = String(fd.get("target") || "").trim();
      if (["contains", "equals"].includes(assertCheck) && !assertTarget) {
        $("details.ic-sc-details", form)?.setAttribute("open", "");
        showFormError("target", `Outcome check "${assertCheck}" requires matching text.`);
        return;
      }
    }

    let repCount = 1;
    let repDelay = 0;
    if (active.has("repeat")) {
      const rawRepCount = String(fd.get("repeat_count") ?? "1").trim();
      const rawRepDelay = String(fd.get("repeat_delay_ms") ?? "0").trim();
      const parsedCount = Number(rawRepCount);
      if (!/^\d+$/.test(rawRepCount) || parsedCount < 1 || parsedCount > 50) {
        $("details.ic-sc-details", form)?.setAttribute("open", "");
        showFormError("repeat_count", "Repeat action: Enter a whole number between 1 and 50.");
        return;
      }
      const parsedDelay = Number(rawRepDelay);
      if (!/^\d+$/.test(rawRepDelay) || parsedDelay < 0) {
        $("details.ic-sc-details", form)?.setAttribute("open", "");
        showFormError("repeat_delay_ms", "Repeat delay: Enter a whole number of at least 0 ms.");
        return;
      }
      repCount = parsedCount;
      repDelay = parsedDelay;
    }

    snapshotHistory();
    node.device_id = String(fd.get("device_id") || "");
    node.target_device_id = active.has("target_device_id") ? String(fd.get("target_device_id") || "") : "";
    node.inputs = parsedInputs;
    const previousSession = { ...(node.session_inputs || {}) };
    const knownSessNames = new Set((app?.session_fields || []).map((f) => f.name));
    node.session_inputs = {};
    for (const [sk, sv] of Object.entries(previousSession)) {
      if (!knownSessNames.has(sk) && !removedUnavail.has(`sess:${sk}`) && sv !== undefined) {
        node.session_inputs[sk] = _clonePreservedValue(sv);
      }
    }
    for (const [k, v] of fd.entries()) {
      if (k.startsWith("sess:")) {
        const name = k.slice(5);
        const val = String(v);
        if (val === "") continue;
        const src = form._resolvedContext?.sources?.[`session:${name}`];
        const inherited = String(form._resolvedContext?.session_inputs?.[name] ?? "");
        const wasExplicit = String(previousSession[name] ?? "") !== "";
        const fromProfile = src && ["app_profile", "device_profile", "scenario_default"].includes(src.source);
        if (!wasExplicit && fromProfile && val === inherited) continue;
        node.session_inputs[name] = val;
      } else if (k === "ctrl:count") {
        node.control = { ...(node.control || {}), count: Math.max(1, Number(v || 2)) };
      } else if (k === "ctrl:expression") {
        node.control = { ...(node.control || {}), expression: String(v || "on_success") };
      }
    }
    const def = state.scenario.defaults || {};
    const polKeys = ["capture_screenshot", "record_gtl", "delay_before_ms", "timeout_s", "max_attempts", "backoff_ms", "on_failure", "require_app_version"];
    node.overrides = polKeys.filter((pk) => active.has(pk));
    if (repCount > 1 || repDelay > 0) node.overrides.push("repeat");
    node.repeat = { count: repCount, delay_ms: repDelay };

    node.timing = {
      delay_before_ms: active.has("delay_before_ms")
        ? Math.max(0, Math.round((Number(fd.get("ovr:delay_before_s") || 0) || 0) * 1000))
        : Number(def.delay_before_ms ?? 0),
      timeout_s: active.has("timeout_s")
        ? Math.max(5, Math.min(600, Number(fd.get("timeout_s") || 120) || 120))
        : Number(def.timeout_s ?? 120),
    };
    node.retry = {
      max_attempts: active.has("max_attempts")
        ? Math.max(1, Math.min(5, Number(fd.get("max_attempts") || 1) || 1))
        : Number(def.max_attempts ?? 1),
      backoff_ms: active.has("backoff_ms")
        ? Math.max(0, Number(fd.get("backoff_ms") || 500) || 500)
        : Number(def.backoff_ms ?? 500),
    };
    node.on_failure = active.has("on_failure")
      ? String(fd.get("on_failure") || "stop")
      : String(def.on_failure || "stop");
    node.ground_truth = {
      capture_screenshot: active.has("capture_screenshot") ? fd.get("capture_screenshot") === "on" : Boolean(def.capture_screenshot ?? true),
      record_gtl: active.has("record_gtl") ? fd.get("record_gtl") === "on" : Boolean(def.record_gtl ?? true),
      tag: active.has("gt_tag") ? String(fd.get("gt_tag") || "") : "",
    };
    node.preconditions = {
      ...(node.preconditions || {}),
      require_app_version: active.has("require_app_version") ? fd.get("require_app_version") === "on" : Boolean(def.require_app_version ?? true),
    };
    node.assertions = active.has("assertions")
      ? {
          check: String(fd.get("check") || "manual"),
          target: String(fd.get("target") || ""),
          expected: String(fd.get("expected") || ""),
        }
      : { check: "manual", target: "", expected: "" };
    node.advanced = active.has("notes") ? { notes: String(fd.get("notes") || "") } : {};

    const afterApply = form._afterApplyCallback;
    const restoreFoc = Boolean(form._restoreFocusOnApply);
    closeNodeCard({ restoreFocus: restoreFoc && typeof afterApply !== "function" });
    renderCanvas();
    void validateCurrentScenario(true);
    void refreshNextCompat();
    if (typeof afterApply === "function") afterApply();
  });
  $("#node-config-form").addEventListener("input", () => syncNodeCardDirtyIndicator());
  $("#node-config-form").addEventListener("change", () => syncNodeCardDirtyIndicator());
  $("#node-config-form").addEventListener("mousedown", (e) => {
    if (e.target.closest("[data-open-var]")) {
      e.preventDefault();
    }
  });
  $("#node-config-form").addEventListener("click", (e) => {
    const form = $("#node-config-form");
    if (e.target.id === "node-cancel-btn") {
      requestCloseNodeCard(null, { restoreFocus: true });
      return;
    }
    if (e.target.id === "sc-add-ovr-btn") {
      openOverridePicker(e.target);
      return;
    }
    if (e.target.id === "sc-view-inherited-btn" || e.target.id === "sc-foot-status") {
      if (form?.dataset.nodeId) openInheritedSettingsModal(form.dataset.nodeId);
      return;
    }
    const remOvr = e.target.closest("[data-remove-override]");
    if (remOvr) {
      const key = remOvr.dataset.removeOverride;
      form._activeOverrides?.delete(key);
      remOvr.closest("[data-ovr-row]")?.remove();
      form._syncOverrideCounters?.();
      syncNodeCardDirtyIndicator();
      positionNodeCard(form.dataset.nodeId);
      return;
    }
    const pickerOpen = e.target.closest("[data-open-picker]");
    if (pickerOpen) {
      const fkey = pickerOpen.dataset.openPicker;
      const fname = fkey.startsWith("in:") ? fkey.slice(3) : fkey;
      const fdef = form._fieldMap?.[fname];
      const pspec = fdef?.presentation?.picker;
      const inp = $(`[name="${CSS.escape(fkey)}"]`, form);
      if (pspec && window.PumaPickers && inp) {
        const pairedValues = {};
        if (pspec.pair_fields) {
          for (const pairFname of Object.values(pspec.pair_fields)) {
            const pInp = $(`[name="in:${CSS.escape(pairFname)}"]`, form);
            pairedValues[pairFname] = pInp ? String(pInp.value || "").trim() : "";
          }
        }
        window.PumaPickers.open(pspec, {
          title: pspec.label || fdef.presentation?.display_name || fdef.label,
          initialValue: inp.value,
          pairedValues,
          api,
          esc,
          onConfirm: (res) => {
            const applyInputVal = (targetName, newVal, autoTag = false) => {
              const el = $(`[name="in:${CSS.escape(targetName)}"]`, form);
              if (!el) return;
              const wrap = el.closest(".ic-sc-token-wrap");
              const badge = wrap ? $(".ic-sc-var-badge", wrap) : null;
              if (badge) badge.hidden = true;
              el.hidden = false;
              el.value = String(newVal ?? "");
              if (autoTag) el.dataset.autoSynced = "1";
              el.dispatchEvent(new Event("input", { bubbles: true }));
            };
            const fieldsToSet = res.fields && Object.keys(res.fields).length ? res.fields : { [fname]: res.value };
            for (const [k, v] of Object.entries(fieldsToSet)) {
              applyInputVal(k, v, false);
            }
            if (pspec.sync_if_empty && res.meta) {
              for (const [targetField, metaProp] of Object.entries(pspec.sync_if_empty)) {
                const tEl = $(`[name="in:${CSS.escape(targetField)}"]`, form);
                const syncVal = String(res.meta[metaProp] || res.value || "").trim();
                if (tEl && syncVal && (!String(tEl.value || "").trim() || tEl.dataset.autoSynced === "1")) {
                  applyInputVal(targetField, syncVal, true);
                }
              }
            }
            form._syncRouteSubgroupBadge?.();
            positionNodeCard(form.dataset.nodeId);
          },
        });
      }
      return;
    }
    if (e.target.id === "sc-match-endpoints-btn") {
      const orig = String($(`[name="in:origin"]`, form)?.value || "").trim();
      const dest = String($(`[name="in:destination"]`, form)?.value || "").trim();
      const fillIfEmpty = (target, val) => {
        const el = $(`[name="in:${CSS.escape(target)}"]`, form);
        if (el && val && !String(el.value || "").trim()) {
          el.value = val;
          el.dataset.autoSynced = "1";
          el.dispatchEvent(new Event("input", { bubbles: true }));
        }
      };
      fillIfEmpty("origin_suggestion", orig);
      fillIfEmpty("expected_origin", orig);
      fillIfEmpty("destination_suggestion", dest);
      fillIfEmpty("expected_destination", dest);
      form._syncRouteSubgroupBadge?.();
      return;
    }
    const varOpen = e.target.closest("[data-open-var]");
    if (varOpen) {
      e.stopPropagation();
      const curNode = state.scenario.nodes.find((n) => n.id === form.dataset.nodeId);
      openVariablePicker(varOpen, varOpen.dataset.openVar, varOpen.dataset.varKind || "text", form._resolvedContext, curNode?.app_id || "");
      return;
    }
    const openDevBtn = e.target.closest("[data-open-dev-modal]");
    if (openDevBtn) {
      e.stopPropagation();
      void openDeviceConfigModal(openDevBtn.dataset.openDevModal, "accounts");
      return;
    }
    if (e.target.closest("[data-rw-keep]")) {
      $("#sc-recipient-warning", form)?.remove();
      return;
    }
    const rwUse = e.target.closest("[data-rw-use]");
    if (rwUse) {
      const f = rwUse.dataset.rwUse;
      const val = rwUse.dataset.rwVal || "";
      const inp = $(`[name="in:${CSS.escape(f)}"]`, form);
      if (inp) {
        inp.value = val;
        inp.dispatchEvent(new Event("input", { bubbles: true }));
      }
      $("#sc-recipient-warning", form)?.remove();
      return;
    }
    const varClear = e.target.closest("[data-clear-var]");
    if (varClear) {
      const fkey = varClear.dataset.clearVar;
      const wrap = varClear.closest(".ic-sc-token-wrap");
      const inp = wrap ? $(`[name="${CSS.escape(fkey)}"]`, wrap) : null;
      if (inp) {
        inp.value = "";
        inp.hidden = false;
        const badge = $(".ic-sc-var-badge", wrap);
        if (badge) badge.hidden = true;
        wrap.classList.remove("ic-sc-token-var", "ic-sc-token-gen");
        wrap.classList.add("ic-sc-token-empty");
        autosizeTokenInput(inp);
        inp.focus();
      }
      syncNodeCardDirtyIndicator();
      return;
    }
    if (e.target.id === "bp-card-inspect-btn") {
      toggleBlueprintExpanded(form.dataset.nodeId);
      const curNode = state.scenario.nodes.find((n) => n.id === form.dataset.nodeId);
      if (curNode?.blueprint) {
        e.target.textContent = `${curNode.blueprint.expanded ? "Collapse actions" : "Inspect actions"} (${(curNode.blueprint.pinned_snapshot?.steps || []).length})`;
      }
      return;
    }
    if (e.target.id === "bp-card-unlink-btn") {
      void (async () => {
        try {
          const unlinkedScn = await api("scenarios/unlink-blueprint", { scenario: state.scenario, node_id: form.dataset.nodeId });
          snapshotHistory();
          state.scenario = unlinkedScn;
          closeNodeCard();
          renderCanvas();
          scheduleValidation(20);
          toast("Unlinked blueprint into independent editable PUMA actions.");
        } catch (err) { toast(err.message, true); }
      })();
      return;
    }
    if (e.target.id === "bp-card-diff-btn") {
      void openBlueprintDiffModal(form.dataset.nodeId);
      return;
    }
    if (e.target.id === "bp-card-auth-writes-btn") {
      snapshotHistory();
      state.scenario.defaults = { ...(state.scenario.defaults || {}), writes_authorized: true };
      e.target.closest(".ic-sc-safety-bar")?.remove();
      scheduleValidation(20);
      toast("Authorised scenario synthetic writes.");
      return;
    }
    if (e.target.id === "sc-auth-writes-btn") {
      const hid = $("#sc-write-auth-hidden", form);
      const sel = $(`[name="sess:writes_authorized"]`, form);
      if (hid) hid.value = "true";
      if (sel) sel.value = "true";
      form._activeOverrides?.add("sess:writes_authorized");
      $("#sc-write-auth-bar")?.remove();
      syncNodeCardDirtyIndicator();
      return;
    }
    const jsonFix = e.target.closest("[data-json-fix]");
    if (jsonFix) {
      const fname = jsonFix.dataset.jsonFix;
      const area = $(`[name="in:${CSS.escape(fname)}"]`, form);
      if (area) {
        const items = area.value.split(/[\n,]+/).map((s) => s.trim()).filter(Boolean)
          .map((s) => (fname.includes("index") && /^-?\d+$/.test(s)) ? Number(s) : s);
        area.value = JSON.stringify(items);
        $("#node-form-error").hidden = true;
        syncNodeCardDirtyIndicator();
      }
    }
  });

  // Aux dialog Evolution / Validation / Integrations / Step Execution / Profiles actions
  $("#aux-dialog-body").addEventListener("change", (e) => {
    const iconSlot = e.target?.id && $(`[data-app-icon-for="${CSS.escape(e.target.id)}"]`);
    if (iconSlot) iconSlot.innerHTML = appLogo(e.target.value, 16);
    if (e.target.id === "prof-dev" || e.target.id === "prof-app") {
      void loadProfileIntoModal();
    } else if (e.target.id === "int-dev-select") {
      void openIntegrationsModal(e.target.value, state.selectedAppId, "discover");
    } else if (e.target.id === "int-test-scope") {
      const wrap = $("#int-test-action-wrap");
      if (wrap) wrap.hidden = e.target.value !== "single";
    } else if (e.target.id === "int-reg-app") {
      const appObj = state.apps[e.target.value];
      const actSel = $("#int-test-action");
      if (actSel && appObj) {
        actSel.innerHTML = (appObj.actions || []).map((a) => `<option value="${esc(a.id)}">${esc(a.label)}</option>`).join("");
      }
    }
  });
  $("#aux-dialog-body").addEventListener("click", async (e) => {
    const idxStepBtn = e.target.closest("[data-inspect-step-idx]");
    if (idxStepBtn) {
      openStepInspectDialog(Number(idxStepBtn.dataset.inspectStepIdx));
      return;
    }
    if (e.target.id === "ic-step-shot-img") {
      e.target.classList.toggle("ic-test-shot-zoomed");
      return;
    }
    if (e.target.id === "int-reg-manage-btn") {
      const reg = await api("interruptions/rules");
      const rows = (reg.rules || []).map((r) => {
        const revOpts = (r.revisions || []).map((rv) => `<button type="button" class="ic-btn-xs" data-rollback-int-rule="${esc(r.rule_id)}" data-rollback-ver="${Number(rv.version)}">Rollback v${Number(rv.version)}</button>`).join(" ");
        const approveBtn = (r.trust_level === "untrusted_bundle" || r.trust_level === "ai_proposed_pending")
          ? `<button type="button" class="ic-btn-xs" data-approve-int-rule="${esc(r.rule_id)}">Approve</button>` : "";
        return `<div class="ic-issue-row"><span><strong>${esc(r.rule_id)}</strong> v${Number(r.rule_version)} · ${esc(r.category)} (${esc(r.trust_level)}, ver=${esc(r.scope?.app_version_spec || "*")})</span><span>${approveBtn} ${revOpts}</span></div>`;
      }).join("");
      $("#int-reg-list").innerHTML = `<div class="ic-muted">Registry v${Number(reg.registry_version || 1)} (${(reg.rules || []).length} rules)</div>${rows}`;
      return;
    }
    const appIntBtn = e.target.closest("[data-approve-int-rule]");
    if (appIntBtn) {
      await api(`interruptions/rules/${encodeURIComponent(appIntBtn.dataset.approveIntRule)}/approve`, {});
      toast("Approved interruption rule.");
      $("#int-reg-manage-btn")?.click();
      return;
    }
    const rbIntBtn = e.target.closest("[data-rollback-int-rule]");
    if (rbIntBtn) {
      await api(`interruptions/rules/${encodeURIComponent(rbIntBtn.dataset.rollbackIntRule)}/rollback`, { target_version: Number(rbIntBtn.dataset.rollbackVer) });
      toast("Rolled back interruption rule.");
      $("#int-reg-manage-btn")?.click();
      return;
    }
    if (e.target.id === "int-res-ai-btn") {
      const xml = $("#int-step-xml-pre")?.textContent || "";
      const cls = await api("interruptions/classify", {
        ui_hierarchy_xml: xml,
        app_id: e.target.dataset.appId || "",
        app_version: e.target.dataset.appVer || "",
      });
      if (!cls.available) {
        $("#int-res-status").textContent = cls.reason || "No local AI classifier configured.";
      } else {
        const pr = cls.proposed_rule;
        $("#int-res-category").value = pr.category;
        $("#int-res-strategy").value = pr.resolution?.strategy || "stop";
        if (pr.resolution?.selectors?.[0]) $("#int-res-selector").value = pr.resolution.selectors[0];
        $("#int-res-status").textContent = `AI proposed ${pr.category} (confidence ${(cls.confidence * 100).toFixed(0)}%; operator review required before saving).`;
      }
      return;
    }
    if (e.target.id === "int-res-manual-btn") {
      await api("interruptions/resolve", { decision: "manual_handled", remember: false });
      toast("Recorded: handled manually on handset.");
      $("#aux-dialog").close();
      return;
    }
    if (e.target.id === "int-res-stop-btn") {
      await api("interruptions/resolve", { decision: "stop", remember: false });
      toast("Execution stopped per operator decision.");
      $("#aux-dialog").close();
      return;
    }
    if (e.target.id === "int-res-apply-btn") {
      const remember = $("#int-res-remember")?.checked === true;
      const pkg = $("#int-res-pkg")?.value.trim() || "*";
      const rids = ($("#int-res-rids")?.value || "").split(",").map((s) => s.trim()).filter(Boolean);
      const txt = ($("#int-res-text")?.value || "").trim();
      const sel = ($("#int-res-selector")?.value || "").trim();
      const cat = $("#int-res-category")?.value || "app_popup";
      const verSpec = $("#int-res-ver-scope")?.value || "*";
      const strat = $("#int-res-strategy")?.value || "stop";
      const authRef = ($("#int-res-auth")?.value || "").trim();
      const res = await api("interruptions/resolve", {
        decision: "approve_resolution",
        remember,
        rule: {
          platform: "android",
          category: cat,
          trust_level: "operator_approved",
          scope: {
            app_id: e.target.dataset.appId || "*",
            package: pkg || "*",
            app_version_spec: verSpec,
            device_id: verSpec === "*" ? "*" : (e.target.dataset.devId || "*"),
            account_id: "*",
          },
          signals: {
            package_names: pkg && pkg !== "*" ? [pkg] : [],
            resource_ids: rids,
            text_patterns: txt ? [txt] : [],
            hierarchy_signature: { min_clickable: 1 },
          },
          resolution: { strategy: strat, selectors: sel ? [sel] : [], allow_back: false },
          provenance: { source: "operator_approved", authorisation_ref: authRef },
        },
      });
      toast(res.remembered_rule ? `Resolution recorded & remembered (${res.remembered_rule.rule_id} v${res.remembered_rule.rule_version}).` : "Applied one-time resolution.");
      $("#aux-dialog").close();
      return;
    }
    const ctrl = e.target.closest("[data-ctrl]");
    if (ctrl) {
      if (ctrl.disabled || ctrl.getAttribute("aria-disabled") === "true") {
        toast("Loop, Condition, and Parallel blocks are not supported in this experimental alpha.", true);
        return;
      }
      spawnControlNode(ctrl.dataset.ctrl, ctrl.textContent);
      $("#aux-dialog").close();
      return;
    }
    const fixBtn = e.target.closest("[data-fix-idx]");
    if (fixBtn) {
      const fix = state.activeFixList?.[Number(fixBtn.dataset.fixIdx)];
      if (fix) await applyFix(fix);
      return;
    }
    const tabBtn = e.target.closest("[data-int-tab]");
    if (tabBtn) {
      const targetTab = tabBtn.dataset.intTab;
      for (const b of $$("[data-int-tab]", $("#aux-dialog-body"))) b.setAttribute("aria-pressed", String(b.dataset.intTab === targetTab));
      for (const p of $$("[data-int-panel]", $("#aux-dialog-body"))) p.hidden = p.dataset.intPanel !== targetTab;
      if (targetTab === "upstream") window.PumaUpstreamUpdates?.refresh();
      return;
    }
    const sugBtn = e.target.closest("[data-val-suggest]");
    if (sugBtn) {
      const sug = state.lastValidation?.suggestions?.[Number(sugBtn.dataset.valSuggest)];
      $("#aux-dialog").close();
      if (sug) insertSuggestedIntermediate(sug);
      return;
    }
    try {
      const scafBtn = e.target.closest("[data-int-scaffold]");
      if (scafBtn) {
        const res = await api("integrations/scaffold", {
          package: scafBtn.dataset.intScaffold,
          name: scafBtn.dataset.intName || "",
          app_version: scafBtn.dataset.intVer || "",
          device_id: $("#int-dev-select")?.value || state.defaultDeviceId || "",
        });
        $("#int-scaffold-out").innerHTML = `
          <div class="ic-layer-card">
            <div class="ic-layer-head"><span>Onboarding prompt (ONBOARDING_AGENT.md)</span>
              <button type="button" id="int-import-scaffold-btn" class="ic-btn-xs">Import scaffold</button>
            </div>
            <pre class="ic-log-pre">${esc(res.agent_prompt)}\n\nCommands:\n${esc((res.commands || []).join("\n"))}</pre>
          </div>
        `;
        $("#int-scaffold-out").dataset.scaffoldBundle = JSON.stringify(res.bundle);
        return;
      }
      if (e.target.id === "int-import-scaffold-btn") {
        const bundle = JSON.parse($("#int-scaffold-out").dataset.scaffoldBundle || "{}");
        const imp = await registerReviewedBundle(bundle);
        if (!imp) return;
        await refreshBootstrapCatalog();
        toast(`Imported scaffold '${imp.app_id}' (${imp.supported_version}).`);
        return;
      }
      if (e.target.id === "int-export-btn") {
        const aid = $("#int-bundle-app")?.value;
        if (!aid) return;
        const bundle = await api(`integrations/${encodeURIComponent(aid)}/export`);
        const blob = new Blob([JSON.stringify(bundle, null, 2)], { type: "application/json" });
        const a = document.createElement("a");
        a.href = URL.createObjectURL(blob);
        a.download = `puma-integration-${aid}.json`;
        a.click();
        toast(`Exported '${aid}' integration bundle.`);
        return;
      }
      if (e.target.id === "int-remove-btn") {
        const aid = $("#int-bundle-app")?.value;
        if (!aid) return;
        const route = `integrations/${encodeURIComponent(aid)}/remove`;
        const review = await api(route + "-preview", {});
        if (!review.review_digest) { toast(review.reason, true); return; }
        if (!window.confirm(`Retire ${review.app_id} from the active catalogue? Its files and history will be retained.`)) return;
        await api(route, { review_digest: review.review_digest });
        await refreshBootstrapCatalog();
        toast(`Removed '${aid}' integration from active inventory.`);
        await openIntegrationsModal(state.defaultDeviceId, "", "import");
        return;
      }
      if (e.target.id === "int-import-btn") {
        const rawText = ($("#int-import-json")?.value || "").trim();
        if (!rawText) { toast("Paste an integration bundle JSON payload first.", true); return; }
        const imp = await registerReviewedBundle(JSON.parse(rawText));
        if (!imp) return;
        await refreshBootstrapCatalog();
        toast(`Imported '${imp.app_id}' (${imp.action_count} actions).`);
        await openIntegrationsModal(state.defaultDeviceId, imp.app_id, "import");
        return;
      }
      if (e.target.id === "int-run-reg-btn" || e.target.id === "int-run-compat-btn") {
        const aid = $("#int-reg-app")?.value;
        const did = $("#int-reg-dev")?.value || "";
        const isPhys = e.target.id === "int-run-compat-btn";
        if (isPhys && state.activeCompatibilityId) {
          toast("A compatibility batch is already active.", true);
          return;
        }
        const panel = $("#int-reg-out");
        const reg = isPhys
          ? await watchCompatibility(await api(`integrations/${encodeURIComponent(aid)}/compatibility-test`, {
              device_id: did,
              scope: $("#int-test-scope")?.value || "scenario",
              action_id: $("#int-test-action")?.value || "",
              scenario: state.scenario,
              confirm_artefacts: $("#int-confirm-artefacts")?.checked === true,
              allow_drifted: $("#int-allow-drift")?.checked === true,
              allow_state_changing: $("#int-confirm-artefacts")?.checked === true,
            }), panel)
          : await api(`integrations/${encodeURIComponent(aid)}/regression`, { device_id: did, mode: "offline" });
        if (!reg || !panel?.isConnected) return;
        const statuses = reg.batch_results?.map((row) => ({ ...row, test_status: row.status })) || reg.action_statuses || [];
        const rowsHtml = statuses.map((st) => {
          const badgeCls = st.test_status === "passed" ? "ic-st-tested" : (st.test_status === "failed" ? "ic-st-error" : "ic-st-configured");
          const expTag = st.exploratory && st.test_status === "passed" ? " (exploratory)" : "";
          const errDet = st.exception_type ? ` — <code>${esc(st.exception_type)}: ${esc(st.exception_message || "")}</code>` : "";
          const shotLink = st.screenshot_url ? ` <a href="${esc(st.screenshot_url)}" target="_blank">Screenshot</a>` : "";
          return `<div class="ic-issue-row"><span><code>${esc(st.action_id)}</code> · ${esc(st.reason)}${errDet}${shotLink}</span>` +
            `<span class="ic-badge-pill ${badgeCls}">${esc(st.test_status)}${esc(expTag)}</span></div>`;
        }).join("");
        panel.innerHTML = `<div class="ic-layer-card"><div class="ic-layer-head"><strong>${esc(reg.name)}</strong>` +
          `<span class="ic-badge-pill">${esc(reg.batch_status || reg.status_label || reg.status)}</span></div>` +
          `<div class="ic-muted">${esc(reg.version_status_label || "")} · Pinned: <code>${esc(reg.pinned_version)}</code> · Installed: <code>${esc(reg.installed_version)}</code></div>` +
          `<div class="ic-muted">Passed: ${reg.passing_actions.length} · Failed: ${reg.failing_actions.length} · Blocked: ${(reg.blocked_actions || []).length} · Pending/Unattempted: ${(reg.pending_actions || []).length}</div>` +
          `<div style="margin-top:8px;max-height:240px;overflow-y:auto;">${rowsHtml}</div></div>`;
        return;
      }
      if (e.target.id === "int-commission-btn") {
        const aid = $("#int-reg-app")?.value;
        const did = $("#int-reg-dev")?.value || "";
        const com = await api(`integrations/${encodeURIComponent(aid)}/repair-commission`, { device_id: did });
        $("#int-reg-out").innerHTML = `<pre class="ic-log-pre">${esc(com.commission_markdown)}</pre>`;
        return;
      }
      if (e.target.id === "reg-dev-save-btn") {
        const alias = ($("#reg-dev-alias")?.value || "").trim();
        const serial = ($("#reg-dev-serial")?.value || "").trim();
        const model = ($("#reg-dev-model")?.value || "").trim() || alias;
        if (!alias || !serial) { toast("Enter phone label and serial.", true); return; }
        const res = await api("devices", { alias, serial, model, platform: "android", form_factor: "physical" });
        const dev = res.device;
        await refreshBootstrapCatalog();
        const assignNid = e.target.dataset.assignNode;
        if (assignNid) {
          const n = state.scenario.nodes.find((x) => x.id === assignNid);
          if (n) n.device_id = dev.id;
        }
        state.defaultDeviceId = dev.id;
        $("#aux-dialog").close();
        renderDeviceControl();
        renderCanvas();
        scheduleValidation(20);
        toast(`Registered '${dev.alias}'.`);
        return;
      }
      if (e.target.id === "drift-cancel-btn") {
        $("#aux-dialog").close();
        return;
      }
      if (e.target.id === "drift-check-btn") {
        await applyFix(JSON.parse(e.target.dataset.driftFix || "{}"));
        return;
      }
      if (e.target.id === "drift-run-anyway-btn") {
        const ids = JSON.parse(e.target.dataset.selectedIds || "[]");
        const fingerprint = state.lastValidation?.fingerprint || "";
        $("#aux-dialog").close();
        await runScenario(ids.length ? ids : null, fingerprint);
        return;
      }
      if (e.target.id === "run-include-prereqs-btn") {
        const ids = JSON.parse(e.target.dataset.expandedIds || "[]");
        $("#aux-dialog").close();
        state.selectedNodes = new Set(ids);
        renderCanvas();
        await runScenario(ids);
        return;
      }
      if (e.target.id === "test-begin-btn") {
        const confirmed = $("#test-confirm-real")?.checked === true;
        if (!confirmed) {
          toast("Confirm the physical execution artefact notice first.", true);
          return;
        }
        const fingerprint = e.target.dataset.exploratoryFingerprint;
        const grant = fingerprint ? (await api("scenarios/exploratory-authorisation", {
          scenario: state.scenario, fingerprint, mode: "step", confirmed_physical_artifacts: true,
        })).grant : "";
        state.activeTest = await api("scenarios/execute", {
          scenario: state.scenario,
          mode: "step",
          confirmed_physical_artifacts: true,
          recording_session_id: state.recActiveId,
          exploratory_grant: grant,
        });
        if (state.activeTest?.scenario_id) state.scenario.id = state.activeTest.scenario_id;
        if (state.activeTest?.scenario_revision != null) state.scenario.revision = Number(state.activeTest.scenario_revision);
        markScenarioClean();
        $("#aux-dialog").close();
        renderCanvas();
        playSound("execution", "start");
      } else if (e.target.id === "save-defaults-btn") {
        if (guardMatchingRunOverlayEdit("update scenario defaults")) return;
        snapshotHistory();
        state.scenario.defaults = {
          ...(state.scenario.defaults || {}),
          timeout_s: Number($("#def-timeout").value || 120),
          delay_before_ms: state.scenario.defaults?.delay_before_ms || 0,
          max_attempts: Number($("#def-retries").value || 1),
          backoff_ms: state.scenario.defaults?.backoff_ms || 500,
          on_failure: $("#def-onfail").value || "stop",
          capture_screenshot: $("#def-shot").checked,
          record_gtl: $("#def-gtl").checked,
          require_app_version: $("#def-ver").checked,
          writes_authorized: $("#def-writes").checked,
          interruption_policy: {
            ...(state.scenario.defaults?.interruption_policy || {}),
            default_app: $("#def-int-default-app")?.value || "dismiss",
            notifications: $("#def-int-notifications")?.value || "dismiss",
            permissions: $("#def-int-permissions")?.value || "stop",
            onboarding: $("#def-int-onboarding")?.value || "dismiss",
            whats_new: $("#def-int-onboarding")?.value || "dismiss",
            updates: state.scenario.defaults?.interruption_policy?.updates || "dismiss",
            session: $("#def-int-session")?.value || "stop",
          },
        };
        toast("Applied scenario defaults.");
        renderCanvas();
        void validateCurrentScenario(true);
      } else if (e.target.id === "save-profile-btn") {
        const did = $("#prof-dev").value;
        const aid = $("#prof-app").value;
        const pkg = state.apps[aid]?.package;
        if (!did || !pkg) return;
        await api("app-profile", {
          device_id: did,
          package: pkg,
          profile: {
            account: $("#prof-acct").value.trim(),
            display: $("#prof-disp").value.trim(),
            contacts: $("#prof-contacts").value.trim(),
            writes_authorized: $("#prof-writes").checked ? "true" : "false",
          },
        });
        toast(`Saved ${state.apps[aid].name} profile cleanly.`);
        void validateCurrentScenario(true);
      } else if (e.target.id === "evo-generate-btn") {
        if (guardMatchingRunOverlayEdit("replace scenario with generated draft")) return;
        const seed = Number($("#evo-seed").value || 1);
        confirmUnsavedScenarioChanges(async () => {
          snapshotHistory();
          state.scenario = await api("scenarios/generate", {
            app_ids: [state.selectedAppId || "firefox"],
            device_ids: state.devices.map((d) => d.id),
            seed, length: 3,
          });
          $("#aux-dialog").close();
          renderCanvas();
        }, () => openEvolutionModal());
      } else if (e.target.id === "evo-mutate-btn") {
        if (guardMatchingRunOverlayEdit("mutate scenario")) return;
        const seed = Number($("#evo-seed").value || 1);
        confirmUnsavedScenarioChanges(async () => {
          snapshotHistory();
          state.scenario = await api("scenarios/mutate", { scenario: state.scenario, seed });
          $("#aux-dialog").close();
          renderCanvas();
        }, () => openEvolutionModal());
      }
    } catch (err) { toast(err.message, true); }
  });
}

function deleteSelected() {
  if (!state.selectedNodes.size && !state.selectedEdgeId) return;
  if (guardMatchingRunOverlayEdit("delete selected items")) return;
  snapshotHistory();
  closeExecNodePopover();
  if (state.selectedEdgeId) {
    state.scenario.edges = state.scenario.edges.filter((e) => e.id !== state.selectedEdgeId);
    state.selectedEdgeId = "";
  }
  if (state.selectedNodes.size) {
    state.scenario.nodes = state.scenario.nodes.filter((n) => !state.selectedNodes.has(n.id));
    state.scenario.edges = state.scenario.edges.filter((e) => !state.selectedNodes.has(e.from) && !state.selectedNodes.has(e.to));
    state.selectedNodes.clear();
  }
  renderCanvas();
  scheduleValidation(40);
  void refreshNextCompat();
}

function duplicateSelected() {
  if (!state.selectedNodes.size) return;
  if (guardMatchingRunOverlayEdit("duplicate selected items")) return;
  snapshotHistory();
  const remap = {};
  const newSel = new Set();
  for (const nid of state.selectedNodes) {
    const orig = state.scenario.nodes.find((n) => n.id === nid);
    if (!orig) continue;
    const copy = structuredClone(orig);
    copy.id = "n-" + Math.random().toString(36).slice(2, 8);
    copy.x += 36;
    copy.y += 36;
    remap[nid] = copy.id;
    newSel.add(copy.id);
    state.scenario.nodes.push(copy);
  }
  for (const e of [...state.scenario.edges]) {
    if (remap[e.from] && remap[e.to]) {
      state.scenario.edges.push({
        id: "e-" + Math.random().toString(36).slice(2, 7),
        from: remap[e.from], to: remap[e.to], condition: e.condition,
      });
    }
  }
  state.selectedNodes = newSel;
  renderCanvas();
  scheduleValidation(40);
}

function groupSelected() {
  if (guardMatchingRunOverlayEdit("group selected items")) return;
  if (state.selectedNodes.size < 2) {
    toast("Select at least 2 boxes (Shift+Click) to group.", true);
    return;
  }
  snapshotHistory();
  state.scenario.groups.push({
    id: "grp-" + Math.random().toString(36).slice(2, 6),
    name: `Group ${state.scenario.groups.length + 1}`,
    node_ids: Array.from(state.selectedNodes),
    collapsed: false,
  });
  renderCanvas();
}

const MANUAL_DEVICE_KEY = "puma-canvas-manual-device";
const MANUAL_APP_KEY = "puma-canvas-manual-application";

function localDateTimeValue(date = new Date()) {
  const pad = (n) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`;
}

const RECORDED_TIME_PATTERN = /^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})(?::(\d{2})(?:\.\d{3}|\.\d{6})?)?(Z|[+-]\d{2}:\d{2})$/;

export function parseRecordedTimestamp(value) {
  const raw = String(value == null ? "" : value).trim();
  if (!raw) return { ok: false, value: "", offset: "", error: "Enter the time performed." };
  const match = RECORDED_TIME_PATTERN.exec(raw);
  if (!match) {
    return {
      ok: false,
      value: raw,
      offset: "",
      error: "Use a date and time with a UTC offset, for example 2026-01-31T09:15:00+00:00.",
    };
  }
  const year = Number(match[1]);
  const month = Number(match[2]);
  const day = Number(match[3]);
  const hour = Number(match[4]);
  const minute = Number(match[5]);
  const second = Number(match[6] || 0);
  const offset = match[7];
  if (year < 1 || month < 1 || month > 12) {
    return { ok: false, value: raw, offset: "", error: "Use a valid calendar date." };
  }
  const monthEnd = new Date(0);
  monthEnd.setUTCFullYear(year, month, 0);
  const daysInMonth = monthEnd.getUTCDate();
  if (day < 1 || day > daysInMonth) {
    return { ok: false, value: raw, offset: "", error: "Use a valid calendar date." };
  }
  if (hour > 23 || minute > 59 || second > 59) {
    return { ok: false, value: raw, offset: "", error: "Use a 24-hour time between 00:00:00 and 23:59:59." };
  }
  if (offset !== "Z") {
    const offsetHour = Number(offset.slice(1, 3));
    const offsetMinute = Number(offset.slice(4, 6));
    if (offsetHour > 23 || offsetMinute > 59) {
      return { ok: false, value: raw, offset: "", error: "Use a UTC offset between -23:59 and +23:59." };
    }
  }
  return { ok: true, value: raw, offset: offset === "Z" ? "+00:00" : offset, error: "" };
}

export function recordedTimestampNow(date = new Date()) {
  const pad = (n) => String(n).padStart(2, "0");
  const offsetMinutes = -date.getTimezoneOffset();
  const sign = offsetMinutes < 0 ? "-" : "+";
  const absolute = Math.abs(offsetMinutes);
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}` +
    `T${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}` +
    `${sign}${pad(Math.floor(absolute / 60))}:${pad(absolute % 60)}`;
}

export function recordedTimestampPrefill(item) {
  const reported = item?.provenance?.time?.original_occurred_at;
  if (reported) return String(reported);
  return item?.occurred_at ? String(item.occurred_at) : "";
}

const RECORDED_TIME_HINT = "Date and time with a UTC offset, for example 2026-01-31T09:15:00+00:00.";

function setRecordedTimeHint(message) {
  const hint = $("#rec-time-hint");
  if (hint) hint.textContent = message || RECORDED_TIME_HINT;
}

function syncRecorderChrome() {
  const session = state.recording;
  const live = session?.status === "recording";
  const active = Boolean(state.recActiveId);
  const recordBtn = $("#rec-record-btn");
  if (recordBtn) {
    recordBtn.textContent = active ? "Recording" : "Record";
    recordBtn.classList.toggle("ic-rec-live", active);
    recordBtn.setAttribute("aria-expanded", String(active ?
      live && state.recPanelOpen : $("#rec-start-pop")?.hidden === false));
  }
  const manual = $("#rec-manual-btn");
  const stop = $("#rec-stop-btn");
  const review = $("#rec-review-btn");
  const exp = $("#rec-export-btn");
  if (manual) manual.hidden = !live;
  if (stop) stop.hidden = !live;
  if (review) review.hidden = !session || live;
  if (exp) exp.hidden = !session;
}

function renderRecorderPanel() {
  syncRecorderChrome();
  const panel = $("#rec-panel");
  if (!panel) return;
  const session = state.recording;
  panel.hidden = !(state.recPanelOpen && session);
  if (!session || panel.hidden) return;
  const live = session.status === "recording";
  $("#rec-dot").hidden = !live;
  $("#rec-title-text").textContent = live ? "Recording session" : "Recording stopped";
  const count = session.activity_count ?? (session.activities || []).length;
  const captureStatus = [`${count} activit${count === 1 ? "y" : "ies"}`];
  if (session.provenance?.status === "degraded") captureStatus.push("Provenance needs review");
  if (session.provenance?.status === "pending") captureStatus.push("Provenance publication pending");
  const unresolved = session.unresolved_attempts?.length ?? 0;
  if (unresolved) captureStatus.push(`${unresolved} awaiting outcome`);
  if (session.capture_boundary?.bound_executions_at_stop?.length) captureStatus.push("Stop ended capture only");
  $("#rec-count").textContent = captureStatus.join(" · ");
  $("#rec-session-name").textContent = session.name || "";
  const syntheticExports = $("#rec-synthetic-exports");
  if (syntheticExports) {
    syntheticExports.hidden = session.classification !== "synthetic";
    if (syntheticExports.dataset.sessionId !== session.id) {
      syntheticExports.open = false;
      syntheticExports.dataset.sessionId = session.id;
    }
  }
  const history = $("#rec-history");
  if (history) history.hidden = !session;
  const full = Boolean(state.recFullReview);
  const fullButton = $("#rec-full-btn");
  panel.classList.toggle("ic-rec-expanded", full);
  fullButton.textContent = full ? "Compact view" : "Full review";
  fullButton.setAttribute("aria-expanded", String(full));
  const originals = (session.activities || []).filter((item) => !item.correction_of);
  const amendments = new Map();
  const roots = new Map((session.activities || []).map((item) => [item.id, item.correction_of]));
  for (const item of session.activities || []) {
    let root = item.correction_of;
    if (!root) continue;
    while (roots.get(root)) root = roots.get(root);
    if (!amendments.has(root)) amendments.set(root, []);
    amendments.get(root).push(item);
  }
  const limit = full ? state.recVisibleLimit || 100 : 3;
  const effective = (row) => amendments.get(row.id)?.at(-1) || row;
  for (const fixes of amendments.values()) fixes.sort((a, b) => a.seq - b.seq);
  const rows = originals.sort((a, b) => {
    const first = effective(a);
    const second = effective(b);
    return Date.parse(second.occurred_at) - Date.parse(first.occurred_at) || second.seq - first.seq;
  }).slice(0, limit);
  const wrap = $("#rec-table-wrap");
  const stamp = (iso) => !iso ? "" : new Date(iso).toLocaleString([], {
    year: "numeric", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit",
    second: "2-digit", timeZone: "UTC", timeZoneName: "short",
  });
  const timeSources = {
    operator_reported: "Operator-reported time",
    host_recorded_default: "Host record time",
    host_dispatch: "Host dispatch time",
    runner_supplied: "Runner-supplied time",
  };
  wrap.innerHTML = rows.length ? rows.map((original) => {
    const fixes = amendments.get(original.id) || [];
    const item = fixes.at(-1) || original;
    const manual = original.source === "manual";
    const source = manual ? "Manual" : original.independently_observed ? "Observed" : "Automated";
    const tone = original.independently_observed ? "observed" : manual ? "manual" : "automated";
    const opRev = item.operator_review || original.operator_review || null;
    const opRevOut = opRev?.outcome || opRev?.verification_outcome || "";
    const opRevMap = { confirmed: "Practitioner: Confirmed", contradicted: "Practitioner: Rejected", inconclusive: "Practitioner: Inconclusive" };
    const opRevBadge = opRevOut
      ? '<span class="ic-rec-badge tone-practitioner-' + esc(opRevOut) + '" title="Practitioner confirmation by ' + esc(opRev?.actor || "practitioner") + ' — distinct from independent observation">' + esc(opRevMap[opRevOut] || "Practitioner: Reviewed") + '</span>'
      : '';
    const technical = original.provenance?.technical_error;
    const params = original.provenance?.parameters || {};
    const diagnostics = [technical, Object.keys(params).length && JSON.stringify(params, null, 2)].filter(Boolean);
    const timeLabel = timeSources[item.provenance?.time?.occurred_source] || "Activity time";
    return '<article class="ic-rec-activity">' +
      '<div class="ic-rec-activity-head"><strong>' + esc(item.activity) + '</strong>' +
      '<span>' + timeLabel + ' <time datetime="' + esc(item.occurred_at) + '">' +
      esc(stamp(item.occurred_at)) + '</time></span></div>' +
      '<div class="ic-rec-meta">' + esc(item.application) + ' · ' + esc(item.device_label) + '</div>' +
      (item.details ? '<p>' + esc(item.details) + '</p>' : '') +
      '<div class="ic-rec-badges"><span class="ic-rec-badge tone-' + tone + '">' + source + '</span>' +
      opRevBadge +
      '<span>' + esc(original.outcome) + '</span>' +
      (fixes.length ? '<span class="ic-rec-amended">Amended</span>' : '') + '</div>' +
      (full ? '<div class="ic-rec-row-actions"><button type="button" class="ic-rec-correct" data-rec-correct="' +
        esc(original.id) + '" data-rec-prefill="' + esc(item.id) + '">Correct activity</button></div>' : '') +
      (full && fixes.length ? '<details><summary>Amendment history (' + fixes.length + ')</summary>' +
        '<p><strong>Original</strong> ' + esc(original.activity) + ' · ' + esc(original.details) + '</p>' +
        fixes.map((fix) => '<p><strong>Recorded at ' + esc(stamp(fix.recorded_at)) + '</strong> ' + esc(fix.activity) +
          ' · ' + esc(fix.device_label) + ' · ' + esc(fix.application) + ' · ' + esc(fix.details) + '</p>').join("") +
        '</details>' : '') +
      (full && diagnostics.length ?
        '<details><summary>Technical details</summary><pre>' + esc(diagnostics.join("\n")) + '</pre></details>' : '') +
      '</article>';
  }).join("") : '<p class="ic-rec-empty">No activities recorded yet.</p>';
  if (!full && count > 3) {
    wrap.insertAdjacentHTML("afterbegin",
      '<div class="ic-rec-compact-banner"><span>Showing latest ' + rows.length + ' of ' + Number(count) + ' recorded activities</span>' +
      '<button type="button" class="ic-btn-xs" data-rec-open-full="1">Open full review</button></div>');
  }
  if (full && rows.length < originals.length) {
    wrap.insertAdjacentHTML("beforeend", '<button type="button" class="ic-pill" data-rec-more>Load older activities</button>');
  }
  const form = $("#rec-manual-form");
  const showForm = state.recFormOpen && (live || state.recCorrectOf);
  if (form) form.hidden = !showForm;
  const title = $(".ic-rec-form-title", form);
  const addBtn = $("#rec-add-btn");
  if (title) title.textContent = state.recCorrectOf ? "Correct activity" : "Add manual activity";
  if (addBtn) addBtn.textContent = state.recCorrectOf ? "Save correction" : "+ Add activity";
  syncRecorderChrome();
}

function appIdForName(name) {
  const text = String(name || "").trim().toLowerCase();
  if (!text) return "";
  for (const id of state.appIds) {
    const app = state.apps[id] || {};
    for (const key of [id, app.name, app.package]) {
      if (String(key || "").toLowerCase() === text) return id;
    }
  }
  return "";
}

export function manualActivitySuggestions(application) {
  const appId = appIdForName(application);
  const ids = appId ? [appId] : [];
  const labels = [];
  const seen = new Set();
  for (const id of ids) {
    for (const act of state.apps[id]?.actions || []) {
      const label = act.label || act.id;
      if (!label || seen.has(label)) continue;
      seen.add(label);
      labels.push(label);
    }
  }
  return labels.sort((a, b) => a.localeCompare(b));
}

function fillActivitySuggestions() {
  const acts = $("#rec-activity-list");
  if (!acts) return;
  const application = $("#rec-application")?.value || "";
  acts.innerHTML = manualActivitySuggestions(application)
    .map((label) => `<option value="${esc(label)}"></option>`).join("");
}

function fillManualSuggestions() {
  const devices = $("#rec-device-list");
  const apps = $("#rec-app-list");
  if (devices) {
    devices.innerHTML = state.devices.map((d) => `<option value="${esc(d.alias)}"></option>`).join("");
  }
  if (apps) {
    const names = state.appIds.map((id) => state.apps[id]?.name).filter(Boolean);
    apps.innerHTML = [...new Set(names)].sort((a, b) => a.localeCompare(b)).map((name) => `<option value="${esc(name)}"></option>`).join("");
  }
  fillActivitySuggestions();
}

function openManualForm(prefill = null) {
  if (!state.recording) return;
  if (state.recording.status !== "recording" && !prefill) {
    toast("Start a recording before adding a manual activity.", true);
    return;
  }
  state.recPanelOpen = true;
  state.recFormOpen = true;
  state.recCorrectOf = prefill?.id || "";
  const timeField = $("#rec-time");
  if (timeField) timeField.value = prefill ? recordedTimestampPrefill(prefill) : recordedTimestampNow();
  setRecordedTimeHint("");
  $("#rec-device").value = prefill?.device_label || localStorage.getItem(MANUAL_DEVICE_KEY) || state.devices.find((d) => d.id === state.defaultDeviceId)?.alias || "";
  $("#rec-application").value = prefill?.application || localStorage.getItem(MANUAL_APP_KEY) || "";
  $("#rec-activity").value = prefill?.activity || "";
  $("#rec-details").value = prefill?.details || "";
  fillManualSuggestions();
  renderRecorderPanel();
  $("#rec-device")?.focus();
}

async function refreshRecording() {
  const id = state.recording?.id;
  if (!id) return;
  try {
    const session = await api(`recording-sessions/${encodeURIComponent(id)}`);
    if (id !== state.recording?.id) return;
    if (session.status === "recording") state.recActiveId = id;
    else if (state.recActiveId === id) state.recActiveId = "";
    state.recording = session;
    renderRecorderPanel();
  } catch { /* keep the last session on screen */ }
}

async function openRecordingSession(sessionId) {
  if (!sessionId) return;
  try {
    state.recording = await api(`recording-sessions/${encodeURIComponent(sessionId)}`);
    if (state.recording.status === "recording") state.recActiveId = sessionId;
    else if (state.recActiveId === sessionId) state.recActiveId = "";
    state.recPanelOpen = true;
    state.recFormOpen = false;
    state.recCorrectOf = "";
    $("#rec-start-pop").hidden = true;
    renderRecorderPanel();
  } catch (err) { toast(err.message, true); }
}

function renderSessionHistory(container, sessions) {
  if (!container) return;
  container.innerHTML = (sessions || []).map((s) =>
    `<button type="button" class="ic-menu-item" data-rec-open="${esc(s.id)}"><span>${esc(s.name)}</span><span class="ic-muted">${esc(s.status)} · ${s.activity_count || 0}</span></button>`
  ).join("") || `<div class="ic-muted" style="padding:6px;">No earlier recordings.</div>`;
}

async function loadSessionHistory(container) {
  if (!container) return;
  try {
    const sessions = await api("recording-sessions");
    renderSessionHistory(container, sessions || []);
  } catch (err) {
    container.innerHTML = `<div class="ic-muted" style="padding:6px;">${esc(err.message)}</div>`;
  }
}

async function openRecordingMenu() {
  const pop = $("#rec-start-pop");
  if (!pop) return;
  if (state.recActiveId && state.recording?.id !== state.recActiveId) {
    await openRecordingSession(state.recActiveId);
    return;
  }
  if (state.recording?.status === "recording") {
    state.recPanelOpen = !state.recPanelOpen;
    if (state.recPanelOpen) void refreshRecording();
    renderRecorderPanel();
    return;
  }
  const opening = pop.hidden;
  closePopovers(opening ? "rec-start-pop" : "");
  pop.hidden = !opening;
  $("#rec-record-btn")?.setAttribute("aria-expanded", opening ? "true" : "false");
  if (!opening) return;
  const stamp = localDateTimeValue().replace("T", " ").slice(0, 16);
  $("#rec-name-input").value = `Recording ${stamp}`;
  try {
    const sessions = await api("recording-sessions");
    renderSessionHistory($("#rec-recent"), sessions || []);
  } catch (err) {
    toast(err.message, true);
  }
}

async function exportRecording(format, synthetic = false) {
  if (!state.recording?.id) return;
  const options = synthetic ? {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-PUMA-Token": state.config?.token || "" },
    body: JSON.stringify({ mode: "synthetic", authorised: true }),
  } : undefined;
  const resp = await fetch(`/api/recording-sessions/${encodeURIComponent(state.recording.id)}/export.${format}`, options);
  if (!resp.ok) {
    const body = await resp.json().catch(() => ({}));
    throw new Error(body.error || "Could not export the activity record.");
  }
  const blob = await resp.blob();
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  const match = (resp.headers.get("Content-Disposition") || "").match(/filename="([^"]+)"/);
  link.href = url;
  link.download = match?.[1] || "puma-activity." + format;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

function bindRecorder() {
  $("#rec-record-btn")?.addEventListener("click", () => void openRecordingMenu().catch((err) => toast(err.message, true)));
  $("#rec-start-btn")?.addEventListener("click", async () => {
    try {
      const classification = $("#rec-synthetic");
      state.recording = await api("recording-sessions", {
        name: $("#rec-name-input")?.value || "",
        classification: classification?.checked ? "synthetic" : "",
      });
      if (classification) classification.checked = false;
      state.recActiveId = state.recording.id;
      state.recPanelOpen = true;
      state.recFullReview = false;
      state.recVisibleLimit = 100;
      state.recFormOpen = false;
      state.recCorrectOf = "";
      $("#rec-start-pop").hidden = true;
      renderRecorderPanel();
      toast(`Recording “${state.recording.name}”.`);
    } catch (err) { toast(err.message, true); }
  });
  $("#rec-recent")?.addEventListener("click", (ev) => {
    const btn = ev.target.closest("[data-rec-open]");
    if (!btn) return;
    void openRecordingSession(btn.dataset.recOpen);
  });
  $("#rec-manual-btn")?.addEventListener("click", () => openManualForm());
  $("#rec-review-btn")?.addEventListener("click", () => {
    $("#rec-start-pop").hidden = true;
    state.recPanelOpen = true;
    state.recFullReview = true;
    void refreshRecording();
  });
  for (const selector of ["#rec-panel-close", "#rec-hide-btn"]) {
    $(selector)?.addEventListener("click", () => {
      state.recPanelOpen = false;
      renderRecorderPanel();
    });
  }
  $("#rec-history")?.addEventListener("toggle", (ev) => {
    if (ev.target.open) void loadSessionHistory($("#rec-history-list"));
  });
  $("#rec-history-list")?.addEventListener("click", (ev) => {
    const btn = ev.target.closest("[data-rec-open]");
    if (!btn) return;
    void openRecordingSession(btn.dataset.recOpen);
  });
  $("#rec-stop-btn")?.addEventListener("click", async () => {
    if (!state.recording?.id) return;
    try {
      const id = state.recording.id;
      const session = await api(`recording-sessions/${encodeURIComponent(id)}/stop`, {});
      if (state.recActiveId === id) state.recActiveId = "";
      if (state.recording.id === id) state.recording = session;
      state.recFormOpen = false;
      state.recPanelOpen = true;
      renderRecorderPanel();
      if ($("#rec-history")?.open) void loadSessionHistory($("#rec-history-list"));
      toast("Recording stopped.");
    } catch (err) { toast(err.message, true); }
  });
  $("#rec-full-btn")?.addEventListener("click", () => {
    state.recFullReview = !state.recFullReview;
    renderRecorderPanel();
  });
  $("#rec-form-cancel")?.addEventListener("click", () => {
    state.recFormOpen = false;
    state.recCorrectOf = "";
    renderRecorderPanel();
  });
  for (const [selector, format] of [["#rec-export-xlsx-btn", "xlsx"], ["#rec-export-btn", "csv"], ["#rec-export-jsonl-btn", "jsonl"]]) {
    $(selector)?.addEventListener("click", () => void exportRecording(format).catch((err) => toast(err.message, true)));
  }
  for (const [selector, format] of [["#rec-synthetic-xlsx-btn", "xlsx"], ["#rec-synthetic-csv-btn", "csv"], ["#rec-synthetic-jsonl-btn", "jsonl"]]) {
    $(selector)?.addEventListener("click", () => void exportRecording(format, true).catch((err) => toast(err.message, true)));
  }
  $("#rec-time")?.addEventListener("input", () => {
    const value = $("#rec-time")?.value?.trim() || "";
    if (!value) {
      setRecordedTimeHint("");
      return;
    }
    const parsed = parseRecordedTimestamp(value);
    setRecordedTimeHint(parsed.ok ? "" : parsed.error);
  });
  $("#rec-now-btn")?.addEventListener("click", () => {
    const field = $("#rec-time");
    if (!field) return;
    field.value = recordedTimestampNow();
    setRecordedTimeHint("");
    field.focus();
  });
  $("#rec-application")?.addEventListener("input", () => fillActivitySuggestions());
  $("#rec-application")?.addEventListener("change", () => fillActivitySuggestions());
  $("#rec-manual-form")?.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    if (!state.recording?.id) return;
    const reportedTime = $("#rec-time")?.value?.trim() || "";
    if (reportedTime) {
      const parsed = parseRecordedTimestamp(reportedTime);
      if (!parsed.ok) {
        setRecordedTimeHint(parsed.error);
        toast(parsed.error, true);
        $("#rec-time")?.focus();
        return;
      }
    }
    const body = {
      occurred_at: reportedTime,
      device: $("#rec-device")?.value || "",
      application: $("#rec-application")?.value || "",
      activity: $("#rec-activity")?.value || "",
      details: $("#rec-details")?.value || "",
    };
    try {
      if (state.recCorrectOf) {
        await api(`recording-sessions/${encodeURIComponent(state.recording.id)}/activities/${encodeURIComponent(state.recCorrectOf)}/correct`, body);
      } else {
        await api(`recording-sessions/${encodeURIComponent(state.recording.id)}/manual`, body);
      }
      localStorage.setItem(MANUAL_DEVICE_KEY, body.device);
      localStorage.setItem(MANUAL_APP_KEY, body.application);
      state.recCorrectOf = "";
      state.recFormOpen = false;
      await refreshRecording();
    } catch (err) { toast(err.message, true); }
  });
  $("#rec-table-wrap")?.addEventListener("click", (ev) => {
    if (ev.target.closest("[data-rec-open-full]")) {
      state.recFullReview = true;
      renderRecorderPanel();
      return;
    }
    if (ev.target.closest("[data-rec-more]")) {
      state.recVisibleLimit = (state.recVisibleLimit || 100) + 100;
      renderRecorderPanel();
      return;
    }
    const btn = ev.target.closest("[data-rec-correct]");
    if (!btn || !state.recording) return;
    const item = (state.recording.activities || []).find((row) => row.id === btn.dataset.recPrefill);
    if (item) openManualForm({ ...item, id: btn.dataset.recCorrect });
  });
}

function bindSoundControls() {
  const sfx = window.PumaSound;
  const btn = $("#sound-btn");
  const pop = $("#sound-popover");
  if (!btn || !pop) return;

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
    for (const cat of ["alerts", "execution", "interface"]) {
      const enEl = $(`#sound-${cat}-enabled`);
      const cVolEl = $(`#sound-${cat}-volume`);
      if (enEl && cfg[cat]) enEl.checked = Boolean(cfg[cat].enabled);
      if (cVolEl && cfg[cat]) cVolEl.value = String(Math.round(Number(cfg[cat].volume ?? 0.5) * 100));
    }
  };

  sfx?.subscribe(syncUi);

  btn.addEventListener("click", () => {
    const willOpen = pop.hidden;
    closePopovers(willOpen ? "sound-popover" : "");
    pop.hidden = !willOpen;
    btn.setAttribute("aria-expanded", String(!pop.hidden));
  });

  $("#sound-master-mute")?.addEventListener("change", (e) => {
    sfx?.setMuted(e.target.checked);
  });
  $("#sound-master-volume")?.addEventListener("input", (e) => {
    sfx?.setMasterVolume(Number(e.target.value) / 100);
  });
  for (const cat of ["alerts", "execution", "interface"]) {
    $(`#sound-${cat}-enabled`)?.addEventListener("change", (e) => {
      sfx?.setCategoryEnabled(cat, e.target.checked);
    });
    $(`#sound-${cat}-volume`)?.addEventListener("input", (e) => {
      sfx?.setCategoryVolume(cat, Number(e.target.value) / 100);
    });
  }
  for (const prevBtn of $$("[data-sound-preview]", pop)) {
    prevBtn.addEventListener("click", () => {
      sfx?.preview(prevBtn.dataset.soundPreview);
    });
  }
}

async function boot() {
  try {
    const [config, templates] = await Promise.all([
      api("bootstrap"),
      api("templates"),
      loadAppIconRegistry(),
    ]);
    installCatalog(config);
    window.PumaUpstreamUpdates?.bind(api, config.action_apps);
    state.recording = config.recording_session || null;
    state.recActiveId = state.recording?.id || "";
    state.recPanelOpen = false;
    state.savedScenarios = config.scenarios || [];
    state.blueprintBooks = config.blueprint_library?.books || [];
    state.blueprints = config.blueprint_library?.blueprints || [];
    state.savedTemplates = templates;
    setupEvents();
    bindDeviceConfigModal();
    markScenarioClean();
    $("#load-btn").disabled = false;
    bindRecorder();
    bindSoundControls();
    renderDeviceControl();
    renderInventory();
    renderCanvas();
    renderRecorderPanel();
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
        const isActive = ["running", "cancelling"].includes(srun.state);
        if ($("#run-btn")) $("#run-btn").hidden = isActive;
        if ($("#run-mode-btn")) $("#run-mode-btn").hidden = isActive;
        if ($("#cancel-btn")) $("#cancel-btn").hidden = !isActive;
        renderCanvas();
        if (isActive) {
          startRunPolling();
          toast("Reconnected to active execution.");
        }
      } catch { /* ignore stale active run reconnection failure */ }
    }
    if (state.config.preview) {
      const pBadge = $("#preview-mode-badge");
      if (pBadge) pBadge.hidden = false;
      toast("Demonstration mode active — physical device dispatch disabled.");
    }
  } catch (err) {
    const status = $("#inv-catalogue-status");
    if (status) status.textContent = err.message || "Failed to load the catalogue.";
    toast(err.message || "Failed to load PUMA.", true);
  }
}

void boot();
