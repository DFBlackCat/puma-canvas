import { icon } from "./icons.js";

export const $ = (selector, root = document) => root.querySelector(selector);
export const $$ = (selector, root = document) => Array.from(root.querySelectorAll(selector));

export const state = {
  config: null,
  page: "overview",
  overview: null,
  devices: [],
  deviceId: "",
  deviceTab: "summary",
  deviceEpochId: "",
  workspace: null,
  deviceFilter: { q: "", status: "all", page: 0 },
  deviceAppFilter: { q: "", kind: "all" },
  historyFilter: { epoch_id: "", activity_type: "", source: "", q: "", offset: 0, limit: 50 },
  historyPage: null,
  runs: [],
  jobs: [],
  templates: [],
  apps: [],
  catalogue: [],
  fixtures: [],
  reconciliations: [],
  appium: null,
  runFilter: { app: "", outcome: "", selectedIds: new Set() },
  catalogueFilter: { platform: "all", category: "all", q: "" },
  draft: null,
  draftDirty: false,
  previewDeviceId: "",
  previewBindings: null,
  batch: [{ device_id: "", key: "" }],
  batchConfirmed: false,
  batchPreflight: {},
  batchIdempotencyKey: "",
  regression: null,
  shortcutsEnabled: true,
  lastRefresh: "",
  dialogStack: [],
  consoleJob: null,
  activeRunId: null,
  renderHook: null,
};

let noticeTimer = null;

export function blankDraft() {
  const firstApp = state.apps?.[0]?.id || "firefox";
  return { name: "", steps: [], kind: "actions", app_id: firstApp, session_inputs: {} };
}

export function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (ch) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[ch]
  );
}

export function safe(value, fallback = "—") {
  return esc(value === undefined || value === null || value === "" ? fallback : value);
}

export function num(value) {
  return Number(value || 0).toLocaleString();
}

export function localTime(value) {
  if (!value) return "—";
  const dt = new Date(value);
  if (Number.isNaN(dt.getTime())) return safe(value);
  return esc(new Intl.DateTimeFormat("en-GB", { dateStyle: "medium", timeStyle: "short" }).format(dt));
}

export function utcStamp(value, offset = "") {
  if (!value) return "—";
  const text = String(value).replace("T", " ").replace(/\.\d+/, "");
  return esc(text + (offset && !text.includes("+") && !text.endsWith("Z") ? " " + offset : ""));
}

export function formatBytes(value) {
  const n = Number(value || 0);
  if (n < 1024) return `${num(n)} B`;
  if (n < 1024 ** 2) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / 1024 ** 2).toFixed(1)} MB`;
}

export function newIdempotencyKey() {
  return "idem-" + Math.random().toString(36).slice(2, 10) + "-" + Date.now().toString(36);
}

const STAMP_MAP = {
  device: ["Connected", "pf-ok", "ok"],
  connected: ["Connected", "pf-ok", "ok"],
  ready: ["Ready", "pf-ok", "ok"],
  matched: ["Matched", "pf-ok", "ok"],
  pass: ["Passed", "pf-ok", "ok"],
  passed: ["Passed", "pf-ok", "ok"],
  confirmed: ["Confirmed", "pf-ok", "ok"],
  login_confirmed: ["Login confirmed", "pf-ok", "ok"],
  verified: ["Verified", "pf-ok", "ok"],
  completed: ["Completed", "pf-ok", "ok"],
  reviewed: ["Reviewed", "pf-ok", "ok"],

  offline: ["Offline", "pf-pending", "warn"],
  blocked: ["Blocked", "pf-error", "error"],
  fail: ["Failed", "pf-error", "error"],
  failed: ["Failed", "pf-error", "error"],
  contradicted: ["Contradicted", "pf-error", "error"],
  missing: ["Missing", "pf-error", "error"],
  hash_mismatch: ["Hash mismatch", "pf-error", "error"],
  mismatch: ["Version differs", "pf-pending", "warn"],
  review_required: ["Needs review", "pf-pending", "warn"],
  inconclusive: ["Inconclusive", "pf-pending", "warn"],
  pending: ["Pending", "pf-pending", "warn"],
  queued: ["Queued", "pf-pending", "warn"],
  running: ["Running", "pf-pending", "warn"],
  cancel_requested: ["Cancel requested", "pf-pending", "warn"],
  cancelled: ["Cancelled", "", "unknown"],
  interrupted: ["Interrupted", "pf-error", "error"],
  not_confirmed: ["Not confirmed", "pf-error", "error"],
  not_checked: ["Not checked", "", "unknown"],
  unknown: ["Unknown", "", "unknown"],
  unsupported: ["Unsupported", "", "unknown"],
  unverified: ["Unverified", "pf-pending", "warn"],
  unavailable: ["Unavailable", "pf-error", "error"],
  conflict: ["Conflict", "pf-error", "error"],
};

export function statusStamp(rawValue, customLabel = "") {
  const key = String(rawValue || "unknown").trim().toLowerCase().replace(/\s+/g, "_");
  const [defaultLabel, cls, ic] = STAMP_MAP[key] || [String(rawValue || "Unknown").replaceAll("_", " "), "", "unknown"];
  const label = customLabel || defaultLabel;
  return `<span class="pf-stamp ${cls}">${icon(ic)}<span>${esc(label)}</span></span>`;
}

export function actionBtn(label, name, value = "", cls = "", extraAttrs = "") {
  return `<button type="button" class="pf-btn ${cls}" data-action="${esc(name)}" data-value="${esc(value)}" ${extraAttrs}>${esc(label)}</button>`;
}

export function windowPanel(title, body, headerRight = "", extraCls = "") {
  return `<section class="pf-panel ${extraCls}">${
    headerRight
      ? `<div class="pf-panel-head"><h2>${esc(title)}</h2><div class="pf-actions">${headerRight}</div></div>`
      : `<h2>${esc(title)}</h2>`
  }<div class="pf-content">${body}</div></section>`;
}

export function dataTable(columns, rows, emptyText = "No records found.", { numericCols = [], rowAttrs = [] } = {}) {
  if (!rows.length) return `<p class="pf-empty">${esc(emptyText)}</p>`;
  const numSet = new Set(numericCols);
  const head = columns.map((col, idx) =>
    `<th scope="col"${numSet.has(idx) ? ' class="pf-num"' : ""}>${esc(col)}</th>`
  ).join("");
  const body = rows.map((cells, rIdx) => {
    const attrs = rowAttrs[rIdx] || "";
    const tds = cells.map((cell, cIdx) =>
      `<td${numSet.has(cIdx) ? ' class="pf-num"' : ""}>${cell}</td>`
    ).join("");
    return `<tr ${attrs}>${tds}</tr>`;
  }).join("");
  return `<div class="pf-scroll"><table class="pf-table"><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table></div>`;
}

export function dlGrid(pairs) {
  return `<dl class="pf-dl">${pairs.map(([k, v]) => `<div><dt>${esc(k)}</dt><dd>${v}</dd></div>`).join("")}</dl>`;
}

export function alertRow(item) {
  const errCls = item.severity === "error" ? " pf-alert-error" : "";
  let btn = "";
  if (item.target === "reconciliation") btn = actionBtn("Reconcile", "open-reconcile", item.target_id, "pf-btn-sm pf-btn-primary");
  else if (item.target === "device") btn = actionBtn("Open device", "open-device", item.target_id, "pf-btn-sm pf-btn-primary");
  else if (item.target === "run") btn = actionBtn("Inspect run", "open-run", item.target_id, "pf-btn-sm pf-btn-primary");
  else btn = actionBtn("Open runs", "go-runs", "", "pf-btn-sm");
  return `<div class="pf-alert${errCls}"><div><strong>${esc(item.title)}</strong><div><small>${esc(item.impact)} · ${localTime(item.timestamp)}</small></div></div>${btn}</div>`;
}

export function showNotice(message, error = false) {
  const dlgErr = $("#dialog-error");
  if (error && $("#dialog").open) {
    dlgErr.textContent = message;
    dlgErr.hidden = false;
    dlgErr.setAttribute("tabindex", "-1");
    dlgErr.focus();
    return;
  }
  const el = $("#notice");
  el.textContent = message;
  el.classList.toggle("pf-error-toast", error);
  el.hidden = false;
  clearTimeout(noticeTimer);
  noticeTimer = setTimeout(() => { el.hidden = true; }, error ? 9000 : 4500);
}

export async function api(route, data) {
  const options = data === undefined ? {} : {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-PUMA-Token": state.config?.token || "" },
    body: JSON.stringify(data),
  };
  const response = await fetch("/api/" + route, options);
  const text = await response.text();
  let parsed = {};
  try {
    parsed = text ? JSON.parse(text) : {};
  } catch {
    parsed = { error: text || "Invalid server response." };
  }
  if (!response.ok) {
    const err = new Error(parsed.error || `Request failed (${response.status})`);
    err.status = response.status;
    err.current = parsed.current;
    throw err;
  }
  return parsed;
}

export async function refreshData(...keys) {
  const results = await Promise.all(keys.map((k) => api(k)));
  let changed = false;
  keys.forEach((k, i) => {
    const targetKey = k.startsWith("devices/") ? "workspace" : k;
    const prev = JSON.stringify(state[targetKey]);
    const next = JSON.stringify(results[i]);
    if (prev !== next) {
      changed = true;
      state[targetKey] = results[i];
    }
  });
  state.lastRefresh = new Date().toISOString();
  return changed;
}

export function openDialog(title, html, { pushHistory = true } = {}) {
  const dlg = $("#dialog");
  if (pushHistory && dlg.open) {
    state.dialogStack.push({ title: $("#dialog-title").textContent, html: $("#dialog-body").innerHTML });
  } else if (!dlg.open) {
    state.dialogStack = [];
  }
  $("#dialog-error").hidden = true;
  $("#dialog-title").textContent = title;
  $("#dialog-body").innerHTML = html;
  $("#dialog-back").hidden = state.dialogStack.length === 0;
  if (!dlg.open) dlg.showModal();
}

export function popDialog() {
  const prev = state.dialogStack.pop();
  if (!prev) {
    $("#dialog").close();
    return;
  }
  $("#dialog-error").hidden = true;
  $("#dialog-title").textContent = prev.title;
  $("#dialog-body").innerHTML = prev.html;
  $("#dialog-back").hidden = state.dialogStack.length === 0;
}

export function renderStatusStrip() {
  const connected = state.devices.filter((d) => d.state === "device").length;
  const offline = state.devices.length - connected;
  const queued = state.jobs.filter((j) => j.state === "QUEUED").length;
  const running = state.jobs.filter((j) => ["RUNNING", "CANCEL_REQUESTED"].includes(j.state)).length;
  const appium = state.appium;
  const appiumLabel = !appium ? "Appium: UNKNOWN" : appium.ready ? "Appium: READY" : appium.reachable ? "Appium: NOT READY" : "Appium: OFFLINE";
  const envLabel = state.config?.preview ? "PREVIEW MODE (RUNNER DISABLED)" : "LOCAL WORKSPACE";
  const refTime = state.lastRefresh ? new Date(state.lastRefresh).toLocaleTimeString("en-GB", { hour12: false }) : "—";
  const unsaved = state.draftDirty ? " | <strong>UNSAVED DRAFT</strong>" : "";
  $("#env-badge").textContent = state.config?.preview ? "PREVIEW ONLY" : "LOCAL WORKSPACE";
  $("#system-strip").innerHTML =
    `<span><strong>${esc(envLabel)}</strong></span>` +
    `<span>${esc(appiumLabel)}</span>` +
    `<span>Devices: ${num(connected)} connected / ${num(offline)} offline</span>` +
    `<span>Queue: ${num(running)} active / ${num(queued)} queued</span>` +
    `<span>DB: SQLite OK</span>` +
    `<span>Refreshed: ${esc(refTime)}</span>` +
    (unsaved ? `<span><strong>UNSAVED TEMPLATE DRAFT</strong></span>` : "");
}
