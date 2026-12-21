import { esc as defaultEsc } from "/modules/text.js";

const STYLE_ID = "synth-studio-drawer-styles";
const ALLOWED_RELATIONS = ["colleague", "neighbour", "friend", "contact", "household"];
const ALLOWED_APPS = [
  { id: "settings", label: "Settings (brightness 0–100%)" },
  { id: "google_chrome", label: "Google Chrome (visit HTML brief)" },
  { id: "open_camera", label: "Open Camera (take picture)" },
];
const IMPORT_KINDS = [
  { id: "auto", label: "Auto-detect" },
  { id: "csv", label: "CSV (.csv)" },
  { id: "json", label: "JSON (.json)" },
  { id: "jsonl", label: "JSONL (.jsonl / .ndjson)" },
  { id: "text", label: "Plain text (.txt / .md)" },
  { id: "media", label: "Media file or folder" },
];
const DEFAULT_SUPPORTED_ACTIONS = {
  settings: ["set_brightness"],
  google_chrome: ["visit_url", "navigate", "open_url", "check_open_tab"],
  open_camera: ["take_picture", "take_photo", "capture_photo"],
};

const SAFE_PNG_DATA_URI_RE = /^data:image\/png;base64,[A-Za-z0-9+/=]+$/;
const SAFE_PREVIEW_PATH_RE = /^\/api\/synthetic-studio\/preview\/studio_s\d+_[0-9a-f]{12}\/(?:preview\.html|case_brief\.html)$/;
const EMULATOR_SERIAL_RE = /^emulator-\d{4,5}$/;

function plural(count, singular, pluralWord = `${singular}s`) {
  const n = Number(count || 0);
  return `${n} ${n === 1 ? singular : pluralWord}`;
}

function humaniseSourceContext(raw) {
  const clean = String(raw || "").trim();
  if (!clean) return "";
  const map = {
    farm: "Farm",
    blueprints: "Blueprints",
    build: "Build",
    canvas: "Canvas",
    journal: "Journal",
  };
  const key = clean.toLowerCase();
  if (Object.prototype.hasOwnProperty.call(map, key)) return map[key];
  return clean.charAt(0).toUpperCase() + clean.slice(1);
}

function injectStyles() {
  if (typeof document === "undefined" || document.getElementById(STYLE_ID)) return;
  const style = document.createElement("style");
  style.id = STYLE_ID;
  style.textContent = `
.syn-backdrop {
  position: fixed;
  inset: 0;
  z-index: 90;
  background: rgba(15, 23, 42, 0.48);
  display: flex;
  justify-content: flex-end;
}
.syn-drawer {
  width: min(780px, calc(100vw - 48px));
  max-width: 100vw;
  height: 100%;
  background: var(--ic-bg, #ffffff);
  color: var(--ic-text, #18181b);
  border-left: 1px solid var(--ic-border-strong, #d4d4d8);
  box-shadow: var(--ic-shadow-lg, 0 14px 36px rgba(15, 23, 42, 0.18));
  display: flex;
  flex-direction: column;
  font-family: var(--ic-font-sans, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif);
  font-size: var(--ic-fs-md, 13px);
}
[data-theme="dark"] .syn-drawer {
  background: var(--ic-bg, #151b25);
  color: var(--ic-text, #edf3fb);
  border-left-color: var(--ic-border-strong, #3b475a);
}
.syn-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 12px 18px;
  border-bottom: 1px solid var(--ic-border, #e4e4e7);
  background: var(--ic-surface-subtle, #fafafa);
}
.syn-head h2 { margin: 0; font-size: 15.5px; color: var(--ic-text, #09090b); }
.syn-banner {
  padding: 6px 18px;
  font-size: 11px;
  font-weight: 600;
  background: var(--ic-warn-wash, #fff7ed);
  color: var(--ic-warn-ink, #9a3412);
  border-bottom: 1px solid var(--ic-warn-border, #fdba74);
}
[data-theme="dark"] .syn-banner {
  background: rgba(217, 119, 6, 0.16);
  color: #fcd34d;
  border-bottom-color: rgba(245, 158, 11, 0.42);
}
.syn-banner.is-import {
  background: var(--ic-info-wash, #eff6ff);
  color: var(--ic-accent-ink, #1d4ed8);
  border-bottom-color: var(--ic-info-border, #93c5fd);
}
[data-theme="dark"] .syn-banner.is-import {
  background: rgba(59, 130, 246, 0.16);
  color: #93c5fd;
  border-bottom-color: rgba(96, 165, 250, 0.42);
}
.syn-tabs {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
  padding: 8px 18px 0;
  border-bottom: 1px solid var(--ic-border, #e4e4e7);
  background: var(--ic-surface-subtle, #fafafa);
}
.syn-tab-group { display: flex; gap: 4px; }
.syn-tab {
  border: 1px solid transparent;
  border-bottom: none;
  background: transparent;
  color: var(--ic-text-muted, #52525b);
  padding: 7px 14px;
  border-radius: 6px 6px 0 0;
  cursor: pointer;
  font-weight: 600;
  font-size: 12px;
  white-space: nowrap;
}
.syn-tab:hover { color: var(--ic-text, #18181b); }
.syn-tab.is-active {
  background: var(--ic-bg, #ffffff);
  color: var(--ic-accent-ink, #1d4ed8);
  border-color: var(--ic-border, #e4e4e7);
  margin-bottom: -1px;
  padding-bottom: 8px;
}
[data-theme="dark"] .syn-tab.is-active {
  color: #93c5fd;
}
.syn-subnav {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.syn-subtab {
  border: 1px solid var(--ic-border, #e4e4e7);
  background: var(--ic-bg, #ffffff);
  color: var(--ic-text-secondary, #3f3f46);
  border-radius: 999px;
  padding: 4px 10px;
  font-size: 11.5px;
  font-weight: 600;
  cursor: pointer;
  white-space: nowrap;
}
.syn-subtab.is-active {
  background: var(--ic-accent, #1d4ed8);
  border-color: var(--ic-accent, #1d4ed8);
  color: #ffffff;
}
.syn-body {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 14px 18px;
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.syn-card {
  border: 1px solid var(--ic-border, #e4e4e7);
  border-radius: var(--ic-r-md, 8px);
  padding: 12px;
  background: var(--ic-surface-subtle, #fafafa);
  min-width: 0;
}
.syn-card h3 { margin: 0 0 8px; font-size: 13px; color: var(--ic-text, #09090b); }
.syn-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(195px, 1fr));
  gap: 10px;
}
.syn-grid-2 {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}
@media (max-width: 700px) {
  .syn-grid-2 { grid-template-columns: 1fr; }
}
.syn-field { display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: var(--ic-text-secondary, #3f3f46); min-width: 0; }
.syn-field-wide { grid-column: 1 / -1; }
.syn-input, .syn-select {
  border: 1px solid var(--ic-border-control, #94a3b8);
  background: var(--ic-bg, #ffffff);
  color: var(--ic-text, #18181b);
  border-radius: var(--ic-r-sm, 6px);
  padding: 6px 8px;
  font-size: 12px;
  font-family: inherit;
  min-width: 0;
  width: 100%;
  box-sizing: border-box;
}
.syn-checks { display: flex; flex-wrap: wrap; gap: 8px 14px; font-size: 12px; }
.syn-checks label { display: inline-flex; align-items: center; gap: 6px; cursor: pointer; }
.syn-table-wrap { overflow-x: auto; max-width: 100%; }
.syn-table { width: 100%; border-collapse: collapse; font-size: 12px; }
.syn-table th, .syn-table td {
  text-align: left;
  padding: 6px 8px;
  border-bottom: 1px solid var(--ic-border, #e4e4e7);
  vertical-align: top;
}
.syn-table th { background: var(--ic-surface-muted, #f4f4f5); font-weight: 600; color: var(--ic-text-secondary, #3f3f46); white-space: nowrap; }
.syn-mono { font-family: var(--ic-font-mono, ui-monospace, SFMono-Regular, Menlo, Consolas, monospace); font-size: 11px; overflow-wrap: anywhere; }
.syn-muted { color: var(--ic-text-muted, #52525b); font-size: 11.5px; line-height: 1.4; }
.syn-stats { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
.syn-pill {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 3px 9px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 600;
  line-height: 1.2;
  white-space: nowrap;
  border: 1px solid var(--ic-border, #e4e4e7);
  background: var(--ic-surface-muted, #f4f4f5);
  color: var(--ic-text, #18181b);
}
.syn-pill.is-info { background: #eff6ff; border-color: #bfdbfe; color: #1d4ed8; }
.syn-pill.is-good { background: #f0fdf4; border-color: #bbf7d0; color: #166534; }
.syn-pill.is-warn { background: #fff7ed; border-color: #fdba74; color: #9a3412; }
.syn-pill.is-bad { background: #fef2f2; border-color: #fecaca; color: #991b1b; }
.syn-pill.is-user { background: #f5f3ff; border-color: #c4b5fd; color: #5b21b6; }
[data-theme="dark"] .syn-pill.is-info { background: rgba(59, 130, 246, 0.16); border-color: rgba(96, 165, 250, 0.45); color: #93c5fd; }
[data-theme="dark"] .syn-pill.is-good { background: rgba(34, 197, 94, 0.15); border-color: rgba(74, 222, 128, 0.4); color: #86efac; }
[data-theme="dark"] .syn-pill.is-warn { background: rgba(245, 158, 11, 0.16); border-color: rgba(251, 191, 36, 0.42); color: #fcd34d; }
[data-theme="dark"] .syn-pill.is-bad { background: rgba(239, 68, 68, 0.16); border-color: rgba(248, 113, 113, 0.42); color: #fca5a5; }
[data-theme="dark"] .syn-pill.is-user { background: rgba(139, 92, 246, 0.18); border-color: rgba(196, 181, 253, 0.45); color: #ddd6fe; }
.syn-thumbs { display: grid; grid-template-columns: repeat(auto-fill, minmax(165px, 1fr)); gap: 10px; }
.syn-thumb img { width: 100%; max-width: 160px; height: auto; border-radius: 6px; border: 1px solid var(--ic-border, #e4e4e7); display: block; margin-bottom: 4px; }
.syn-msg { padding: 8px 10px; border: 1px solid var(--ic-border, #e4e4e7); border-left: 3px solid var(--ic-accent, #1d4ed8); border-radius: 6px; background: var(--ic-bg, #ffffff); margin-bottom: 6px; }
.syn-alert { padding: 8px 12px; border-radius: 6px; font-size: 12px; line-height: 1.4; }
.syn-alert.is-error { background: #fef2f2; border: 1px solid #fecaca; color: #991b1b; }
.syn-alert.is-ok { background: #f0fdf4; border: 1px solid #bbf7d0; color: #166534; }
.syn-alert.is-warn { background: #fffbeb; border: 1px solid #fcd34d; color: #92400e; }
[data-theme="dark"] .syn-alert.is-error { background: rgba(239, 68, 68, 0.16); border-color: rgba(248, 113, 113, 0.42); color: #fca5a5; }
[data-theme="dark"] .syn-alert.is-ok { background: rgba(34, 197, 94, 0.15); border-color: rgba(74, 222, 128, 0.4); color: #86efac; }
[data-theme="dark"] .syn-alert.is-warn { background: rgba(245, 158, 11, 0.16); border-color: rgba(251, 191, 36, 0.42); color: #fcd34d; }
.syn-callout-list { margin: 6px 0 0 18px; padding: 0; font-size: 11.5px; display: flex; flex-direction: column; gap: 4px; }
.syn-undo-note {
  font-size: 11.5px;
  color: var(--ic-text-muted, #52525b);
  padding: 6px 10px;
  border-radius: 6px;
  border: 1px dashed var(--ic-border-strong, #cbd5e1);
  background: var(--ic-bg, #ffffff);
}
.syn-foot {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 10px 18px 12px;
  border-top: 1px solid var(--ic-border, #e4e4e7);
  background: var(--ic-surface-subtle, #fafafa);
}
.syn-foot-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.syn-actions { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
.syn-btn {
  border: 1px solid var(--ic-border-strong, #d4d4d8);
  background: var(--ic-bg, #ffffff);
  color: var(--ic-text, #18181b);
  border-radius: var(--ic-r-sm, 6px);
  padding: 6px 11px;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
  white-space: nowrap;
  text-decoration: none;
  display: inline-flex;
  align-items: center;
}
.syn-btn:hover:not(:disabled) { background: var(--ic-surface-muted, #f4f4f5); }
.syn-btn:disabled { opacity: 0.5; cursor: not-allowed; }
.syn-btn-primary {
  background: var(--ic-accent, #1d4ed8);
  border-color: var(--ic-accent, #1d4ed8);
  color: #ffffff;
}
.syn-btn-primary:hover:not(:disabled) { filter: brightness(0.94); background: var(--ic-accent, #1d4ed8); }
.syn-btn-xs { padding: 4px 8px; font-size: 11px; }
`;
  document.head.appendChild(style);
}

async function defaultFetchJson(url, options = {}) {
  const res = await fetch(url, {
    ...options,
    headers: {
      "Content-Type": "application/json",
      ...(options.headers || {}),
    },
  });
  const text = await res.text();
  let data = null;
  try {
    data = text ? JSON.parse(text) : {};
  } catch {
    data = { error: text || `HTTP ${res.status}` };
  }
  if (!res.ok) {
    throw new Error(data?.error || `Request failed (${res.status})`);
  }
  return data;
}

function safePngUri(uri) {
  const raw = String(uri || "").trim();
  return SAFE_PNG_DATA_URI_RE.test(raw) ? raw : "";
}

function safePreviewHref(path) {
  const raw = String(path || "").trim();
  return SAFE_PREVIEW_PATH_RE.test(raw) ? raw : "";
}

function cloneJson(value) {
  return JSON.parse(JSON.stringify(value));
}

function normaliseSupportedMap(raw) {
  const map = new Map();
  const source = raw && typeof raw === "object" ? raw : DEFAULT_SUPPORTED_ACTIONS;
  for (const [appId, actionList] of Object.entries(source)) {
    const key = String(appId || "").trim();
    if (!key) continue;
    if (actionList instanceof Set) {
      map.set(key, actionList);
    } else if (Array.isArray(actionList)) {
      map.set(key, new Set(actionList.map((a) => String(a || "").trim()).filter(Boolean)));
    }
  }
  return map;
}

/**
 * @deprecated Cycle 7 moved test data generation and dataset importing into the
 * full-page Library workspace (`createLibraryWorkspace` in `/modules/library-workspace.js`
 * via `openGenerateDataset()` / `openImportDataset()`). This drawer remains exported
 * for backward compatibility with existing callers and tests.
 */
export const SYNTHETIC_DRAWER_DEPRECATED_MESSAGE =
  "Synthetic Studio generation and dataset importing now live in Library → Datasets & Packs.";

export function createSyntheticDrawer(deps = {}) {
  const esc = typeof deps.esc === "function" ? deps.esc : defaultEsc;
  const fetchJson = typeof deps.fetchJson === "function" ? deps.fetchJson : defaultFetchJson;
  const apiBase = String(deps.apiBase || "/api/synthetic-studio").replace(/\/+$/, "");
  const importUrl = String(deps.importUrl || "/api/synthetic/import-bundle");
  const importDatasetUrl = String(deps.importDatasetUrl || "/api/synthetic/import-dataset");
  const getFarmDevices = typeof deps.getFarmDevices === "function" ? deps.getFarmDevices : () => [];
  const getSupportedActions = typeof deps.getSupportedActions === "function" ? deps.getSupportedActions : null;
  const onScenarioImported = typeof deps.onScenarioImported === "function" ? deps.onScenarioImported : null;
  const onInsertActions = typeof deps.onInsertActions === "function" ? deps.onInsertActions : null;
  const onOpenFarm = typeof deps.onOpenFarm === "function" ? deps.onOpenFarm : null;
  const onClose = typeof deps.onClose === "function" ? deps.onClose : null;

  const state = {
    open: false,
    mode: "generate", // "generate" | "import"
    tab: "configure", // "configure" | "preview" | "provision"
    loading: false,
    error: "",
    notice: "",
    defaults: null,
    config: null,
    generated: null,
    provisionPlan: null,
    provTargetSerial: "",
    provTargetAvd: "",
    provDisposableConfirmed: false,
    provIncludeVideos: true,
    provIncludeVcf: true,
    provIncludeContentContacts: false,
    attributionLayers: {},
    sourceContext: "",
    // User-supplied dataset import state.
    importPath: "",
    importKind: "auto",
    importTargetRole: "device_a",
    importCopyFiles: false,
    importIncludeManualForUnsupported: true,
    importedDataset: null,
  };

  let backdropEl = null;
  let lastFocusedEl = null;

  function onKeyDown(ev) {
    if (state.open && ev.key === "Escape") {
      ev.preventDefault();
      close();
    }
  }

  function isActionAutomated(appId, actionId) {
    const aId = String(appId || "").trim();
    const actId = String(actionId || "").trim();
    if (!aId || !actId) return false;
    const supported = normaliseSupportedMap(getSupportedActions ? getSupportedActions() : null);
    const acts = supported.get(aId);
    if (!acts) return false;
    return acts.has(actId);
  }

  function analyseSuggestedActions(actions) {
    const list = Array.isArray(actions) ? actions : [];
    const automated = [];
    const unsupported = [];
    for (const item of list) {
      if (!item || typeof item !== "object") continue;
      if (isActionAutomated(item.app_id, item.action_id)) {
        automated.push(item);
      } else {
        unsupported.push(item);
      }
    }
    return { automated, unsupported };
  }

  function ensureConfig() {
    if (state.config) return state.config;
    state.config = {
      seed: 42,
      conversation_theme: "harbour bench kit check",
      message_count: 10,
      media_count: 2,
      document_count: 2,
      video_count: 1,
      relative_timeline_hours: 6,
      base_utc: "2026-06-15T09:00:00Z",
      host_port: 18990,
      brightness_pct: 55,
      chrome_tab_index: 1,
      applications: ["settings", "google_chrome"],
      target_devices: [
        {
          role_id: "device_a",
          label: "Primary Test Device (Android 15 AVD)",
          platform: "android",
          persona_slot: "alice",
          serial: "",
        },
      ],
      role_bindings: { device_a: "" },
      participants: [
        {
          persona_id: "p_01",
          blueprint_slot: "alice",
          display_name: "Alice Alder",
          handle: "@alice.alder.s42",
          role_label: "alice_primary",
          bio: "Fictional primary participant.",
          tags: ["synthetic", "alice"],
          phone_number: "07700 900101",
          email: "alice.alder.01@northgate-supplies.example",
          organisation: "Northgate Example Supplies Ltd",
          address: { line1: "1 Example Quay", town: "Brackenbridge", postcode: "ZZ99 1AA", country: "United Kingdom (Fictional)" },
          vault_reference: null,
          synthetic: true,
        },
        {
          persona_id: "p_02",
          blueprint_slot: "bob",
          display_name: "Bob Bramwell",
          handle: "@bob.bramwell.s42",
          role_label: "bob_primary",
          bio: "Fictional secondary participant.",
          tags: ["synthetic", "bob"],
          phone_number: "07700 900102",
          email: "bob.bramwell.02@severn-quay.example",
          organisation: "Severn Quay Mock Studio",
          address: { line1: "2 Fiction Lane", town: "Westford", postcode: "ZZ99 2BB", country: "United Kingdom (Fictional)" },
          vault_reference: null,
          synthetic: true,
        },
      ],
      relationships: [
        {
          edge_id: "edge_01",
          source_id: "p_01",
          target_id: "p_02",
          relation_type: "colleague",
          established_offset_s: -86400,
          notes: "Fictional workplace contact.",
          synthetic: true,
        },
      ],
      synthetic: true,
    };
    return state.config;
  }

  async function loadDefaults() {
    state.loading = true;
    state.error = "";
    render();
    try {
      const data = await fetchJson(`${apiBase}/defaults`, { method: "GET" });
      if (data?.config) {
        state.defaults = cloneJson(data.config);
        state.config = cloneJson(data.config);
      }
      if (data?.attribution_layers) {
        state.attributionLayers = data.attribution_layers;
      }
    } catch (err) {
      state.error = `Could not load content defaults: ${err.message}`;
      ensureConfig();
    } finally {
      state.loading = false;
      render();
    }
  }

  function renderConfigureTab() {
    const cfg = ensureConfig();
    const primaryRole = (cfg.target_devices && cfg.target_devices[0]) || {
      role_id: "device_a",
      label: "Primary Test Device",
      serial: "",
    };
    const appChecks = ALLOWED_APPS.map((app) => {
      const checked = (cfg.applications || []).includes(app.id) ? "checked" : "";
      return `<label><input type="checkbox" data-syn-app="${esc(app.id)}" ${checked}> ${esc(app.label)}</label>`;
    }).join("");

    const participantRows = (cfg.participants || []).map((p, idx) => `
      <tr>
        <td><span class="syn-mono">${esc(p.persona_id)}</span></td>
        <td><input class="syn-input" data-syn-p-idx="${idx}" data-syn-p-field="display_name" value="${esc(p.display_name)}" placeholder="Display name"></td>
        <td><input class="syn-input" data-syn-p-idx="${idx}" data-syn-p-field="handle" value="${esc(p.handle)}" placeholder="@handle"></td>
        <td><input class="syn-input" data-syn-p-idx="${idx}" data-syn-p-field="role_label" value="${esc(p.role_label)}" placeholder="role"></td>
        <td><input class="syn-input syn-mono" data-syn-p-idx="${idx}" data-syn-p-field="phone_number" value="${esc(p.phone_number)}" placeholder="07700 900xxx"></td>
        <td><input class="syn-input syn-mono" data-syn-p-idx="${idx}" data-syn-p-field="email" value="${esc(p.email)}" placeholder="name@domain.example"></td>
        <td><button type="button" class="syn-btn syn-btn-xs" data-syn-remove-p="${idx}" ${(cfg.participants || []).length <= 2 ? "disabled" : ""}>Remove</button></td>
      </tr>`).join("");

    const personaOptions = (cfg.participants || [])
      .map((p) => `<option value="${esc(p.persona_id)}">${esc(p.persona_id)} · ${esc(p.display_name)}</option>`)
      .join("");

    const relRows = (cfg.relationships || []).map((e, idx) => {
      const srcOpts = (cfg.participants || []).map((p) =>
        `<option value="${esc(p.persona_id)}" ${p.persona_id === e.source_id ? "selected" : ""}>${esc(p.persona_id)} · ${esc(p.display_name)}</option>`
      ).join("");
      const dstOpts = (cfg.participants || []).map((p) =>
        `<option value="${esc(p.persona_id)}" ${p.persona_id === e.target_id ? "selected" : ""}>${esc(p.persona_id)} · ${esc(p.display_name)}</option>`
      ).join("");
      const typeOpts = ALLOWED_RELATIONS.map((rt) =>
        `<option value="${esc(rt)}" ${rt === e.relation_type ? "selected" : ""}>${esc(rt)}</option>`
      ).join("");
      return `
        <tr>
          <td><span class="syn-mono">${esc(e.edge_id)}</span></td>
          <td><select class="syn-select" data-syn-r-idx="${idx}" data-syn-r-field="source_id">${srcOpts || personaOptions}</select></td>
          <td><select class="syn-select" data-syn-r-idx="${idx}" data-syn-r-field="target_id">${dstOpts || personaOptions}</select></td>
          <td><select class="syn-select" data-syn-r-idx="${idx}" data-syn-r-field="relation_type">${typeOpts}</select></td>
          <td><button type="button" class="syn-btn syn-btn-xs" data-syn-remove-r="${idx}" ${(cfg.relationships || []).length <= 1 ? "disabled" : ""}>Remove</button></td>
        </tr>`;
    }).join("");

    return `
      <section class="syn-card">
        <h3>Deterministic Parameters <span class="syn-pill is-info" style="margin-left:6px">Generated</span></h3>
        <p class="syn-muted" style="margin:0 0 10px">Generating content creates local offline fixtures only. It never selects, connects to, or modifies any connected device — Farm owns provisioning.</p>
        <div class="syn-grid">
          <label class="syn-field">Seed
            <input class="syn-input syn-mono" type="number" data-syn-cfg="seed" value="${esc(cfg.seed)}">
          </label>
          <label class="syn-field">Conversation theme
            <input class="syn-input" data-syn-cfg="conversation_theme" value="${esc(cfg.conversation_theme)}" maxlength="120">
          </label>
          <label class="syn-field">Messages (1–200)
            <input class="syn-input" type="number" min="1" max="200" data-syn-cfg="message_count" value="${esc(cfg.message_count)}">
          </label>
          <label class="syn-field">PNG images (1–24)
            <input class="syn-input" type="number" min="1" max="24" data-syn-cfg="media_count" value="${esc(cfg.media_count)}">
          </label>
          <label class="syn-field">Documents (1–16)
            <input class="syn-input" type="number" min="1" max="16" data-syn-cfg="document_count" value="${esc(cfg.document_count)}">
          </label>
          <label class="syn-field">Synthetic videos (0–8)
            <input class="syn-input" type="number" min="0" max="8" data-syn-cfg="video_count" value="${esc(cfg.video_count ?? 1)}">
          </label>
          <label class="syn-field">Timeline span (hours)
            <input class="syn-input" type="number" min="1" max="720" data-syn-cfg="relative_timeline_hours" value="${esc(cfg.relative_timeline_hours)}">
          </label>
          <label class="syn-field">Brightness % (0–100)
            <input class="syn-input" type="number" min="0" max="100" data-syn-cfg="brightness_pct" value="${esc(cfg.brightness_pct ?? 55)}">
          </label>
          <label class="syn-field">Chrome tab index
            <input class="syn-input" type="number" min="1" max="20" data-syn-cfg="chrome_tab_index" value="${esc(cfg.chrome_tab_index ?? 1)}">
          </label>
          <label class="syn-field">Host loopback port
            <input class="syn-input" type="number" min="1" max="65535" data-syn-cfg="host_port" value="${esc(cfg.host_port ?? 18990)}">
          </label>
          <label class="syn-field">Target role label
            <input class="syn-input" data-syn-role="label" value="${esc(primaryRole.label || "")}">
          </label>
          <label class="syn-field">Optional planned role serial
            <input class="syn-input syn-mono" data-syn-role="serial" value="${esc(primaryRole.serial || "")}" placeholder="emulator-5556">
          </label>
        </div>
        <div style="margin-top:10px">
          <div class="syn-muted" style="margin-bottom:4px">Applications (pinned PUMA 7.1.0 actions)</div>
          <div class="syn-checks">${appChecks}</div>
        </div>
      </section>

      <section class="syn-card">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;gap:8px;flex-wrap:wrap">
          <h3 style="margin:0">Participants (UK drama 07700 900xxx &amp; .example only)</h3>
          <button type="button" class="syn-btn syn-btn-xs" data-syn-add-p>Add participant</button>
        </div>
        <div class="syn-table-wrap">
          <table class="syn-table">
            <thead><tr><th>ID</th><th>Name</th><th>Handle</th><th>Role</th><th>Phone</th><th>Email</th><th></th></tr></thead>
            <tbody>${participantRows}</tbody>
          </table>
        </div>
      </section>

      <section class="syn-card">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;gap:8px;flex-wrap:wrap">
          <h3 style="margin:0">Relationships</h3>
          <button type="button" class="syn-btn syn-btn-xs" data-syn-add-r>Add edge</button>
        </div>
        <div class="syn-table-wrap">
          <table class="syn-table">
            <thead><tr><th>Edge</th><th>Source</th><th>Target</th><th>Type</th><th></th></tr></thead>
            <tbody>${relRows}</tbody>
          </table>
        </div>
      </section>
    `;
  }

  function renderPreviewTab() {
    const gen = state.generated;
    if (!gen) {
      return `
        <section class="syn-card">
          <h3>No bundle generated yet</h3>
          <p class="syn-muted">Click <strong>Generate Preview</strong> below to build deterministic fictional personas, conversations, PNG media, synthetic AVI video fixtures, documents, and an offline HTML case brief. Connected devices are never selected or modified.</p>
        </section>`;
    }
    const counts = gen.manifest?.summary_counts || {};
    const prev = gen.preview || {};
    const layers = gen.attribution_layers || state.attributionLayers || {};
    const briefHref = safePreviewHref(gen.case_brief_local_url);
    const previewHref = safePreviewHref(gen.preview_url);
    const nodes = Array.isArray(gen.canvas_scenario?.nodes) ? gen.canvas_scenario.nodes : [];
    const { unsupported } = analyseSuggestedActions(nodes);
    const mediaTotal = Number(counts.images || 0) + Number(counts.videos || 0);

    const layerCards = Object.entries(layers).map(([key, info]) => `
      <div class="syn-card" style="background:var(--ic-bg,#ffffff)">
        <div class="syn-pill is-info" style="margin-bottom:4px">${esc(key)}</div>
        <div><strong>${esc(info.label || key)}</strong></div>
        <div class="syn-muted">${esc(info.description || "")}</div>
      </div>`).join("");

    const personaCards = (prev.participants || []).map((p) => `
      <div class="syn-card" style="background:var(--ic-bg,#ffffff)">
        <strong>${esc(p.display_name)}</strong> <span class="syn-muted">${esc(p.persona_id)}</span>
        <div class="syn-muted">${esc(p.handle)} · ${esc(p.role_label)}</div>
        <div class="syn-mono">${esc(p.phone_number)}</div>
        <div class="syn-mono">${esc(p.email)}</div>
      </div>`).join("");

    const thumbs = (prev.images || []).map((img) => {
      const uri = safePngUri(img.data_uri);
      return `
        <div class="syn-thumb">
          ${uri ? `<img src="${uri}" alt="${esc(img.filename)}" width="160" height="120">` : ""}
          <div class="syn-mono">${esc(img.filename)}</div>
          <div class="syn-muted">SHA-256: ${esc(String(img.sha256 || "").slice(0, 16))}…</div>
        </div>`;
    }).join("");

    const videoItems = (prev.videos || []).map((v) =>
      `<li><span class="syn-mono">${esc(v.filename)}</span> (${esc(v.width)}×${esc(v.height)}, ${esc(plural(v.frame_count, "frame"))}, SHA-256 <span class="syn-mono">${esc(String(v.sha256 || "").slice(0, 16))}…</span>)</li>`
    ).join("");

    const docItems = [...(prev.notes || []), ...(prev.documents || [])].map((d) =>
      `<li><span class="syn-mono">${esc(d.relative_path)}</span> (${esc(d.size_bytes)} bytes, SHA-256 <span class="syn-mono">${esc(String(d.sha256 || "").slice(0, 16))}…</span>)</li>`
    ).join("");

    const sampleMsgs = ((prev.conversations?.threads || []).flatMap((t) => t.messages || [])).slice(0, 8).map((m) => `
      <div class="syn-msg">
        <div class="syn-muted">${esc(m.timestamp_utc)} · ${esc(m.sender_id)} → ${esc(m.recipient_id)}</div>
        <div>${esc(m.body)}</div>
      </div>`).join("");

    const unsupportedCallout = unsupported.length ? `
      <div class="syn-alert is-warn">
        <strong>${esc(plural(unsupported.length, "suggested action"))} without a matching automated app mapping</strong>
        <ul class="syn-callout-list">
          ${unsupported.slice(0, 6).map((a) => `<li><span class="syn-mono">${esc(a.app_id || "none")}.${esc(a.action_id || "unknown")}</span> — use a Manual checkpoint or Farm Populate instead.</li>`).join("")}
        </ul>
      </div>` : "";

    return `
      <section class="syn-card">
        <h3>Bundle Summary <span class="syn-pill is-info" style="margin-left:6px">Generated</span></h3>
        <div class="syn-stats" style="margin-bottom:8px">
          <span class="syn-pill is-info">Seed ${esc(gen.manifest?.seed)}</span>
          <span class="syn-pill">${esc(plural(counts.participants || 0, "persona"))}</span>
          <span class="syn-pill">${esc(plural(counts.relationships || 0, "edge"))}</span>
          <span class="syn-pill">${esc(plural(counts.messages || 0, "message"))}</span>
          <span class="syn-pill">${esc(plural(mediaTotal, "media item", "media items"))}</span>
          <span class="syn-pill">${esc(plural(counts.images || 0, "PNG"))}</span>
          <span class="syn-pill">${esc(plural(counts.videos || 0, "video"))}</span>
          <span class="syn-pill">${esc(plural(counts.documents || 0, "doc"))}</span>
          <span class="syn-pill is-good">${esc(plural(nodes.length, "editable action"))}</span>
        </div>
        ${unsupportedCallout}
        <div class="syn-muted" style="margin-top:6px">Manifest SHA-256: <span class="syn-mono">${esc(gen.manifest_sha256)}</span></div>
        <div class="syn-muted">AVD Loopback Brief URL: <span class="syn-mono">${esc(gen.case_brief_url)}</span></div>
        <div style="margin-top:8px;display:flex;flex-wrap:wrap;gap:8px">
          ${briefHref ? `<a class="syn-btn syn-btn-xs" href="${esc(briefHref)}" target="_blank" rel="noopener">Open Case Brief HTML</a>` : ""}
          ${previewHref ? `<a class="syn-btn syn-btn-xs" href="${esc(previewHref)}" target="_blank" rel="noopener">Open Full Offline Preview</a>` : ""}
          ${onOpenFarm ? `<button type="button" class="syn-btn syn-btn-xs" data-syn-open-farm>Open Farm to Populate…</button>` : ""}
        </div>
      </section>

      ${layerCards ? `
      <section class="syn-card">
        <h3>Dual Attribution Layers</h3>
        <div class="syn-grid">${layerCards}</div>
      </section>` : ""}

      <section class="syn-card">
        <h3>Personas</h3>
        <div class="syn-grid-2">${personaCards}</div>
      </section>

      <section class="syn-card">
        <h3>Messages Preview (first 8)</h3>
        ${sampleMsgs || `<div class="syn-muted">No messages generated.</div>`}
      </section>

      <section class="syn-card">
        <h3>Media Thumbnails</h3>
        <div class="syn-thumbs">${thumbs}</div>
        ${videoItems ? `<div style="margin-top:10px"><strong>Synthetic AVI Fixtures</strong><ul style="margin:4px 0 0 18px;padding:0">${videoItems}</ul></div>` : ""}
      </section>

      <section class="syn-card">
        <h3>Notes &amp; Documents</h3>
        <ul style="margin:0 0 0 18px;padding:0">${docItems}</ul>
      </section>
    `;
  }

  function renderProvisionTab() {
    const devices = (getFarmDevices() || []).filter((d) =>
      String(d?.serial || "").startsWith("emulator-") && !d?.protected
    );
    const devOpts = devices.map((d) =>
      `<option value="${esc(d.serial)}" ${d.serial === state.provTargetSerial ? "selected" : ""}>${esc(d.friendly_name || d.avd_name || d.serial)} (${esc(d.serial)})</option>`
    ).join("");
    const serialOk = EMULATOR_SERIAL_RE.test(state.provTargetSerial.trim());
    const canPlan = Boolean(state.generated?.bundle_id && serialOk && state.provDisposableConfirmed);

    const plan = state.provisionPlan;
    const planRows = (plan?.resources || []).map((r) => `
      <tr>
        <td><span class="syn-mono">${esc(r.resource_id)}</span></td>
        <td>${esc(r.resource_type)}</td>
        <td><span class="syn-mono">${esc(r.destination)}</span></td>
        <td><span class="syn-mono">${esc(r.method)}</span></td>
        <td><span class="syn-mono">${esc(String(r.original_sha256 || "—").slice(0, 12))}</span></td>
        <td><span class="syn-pill ${r.result === "verified" ? "is-good" : r.result === "mismatch" ? "is-bad" : ""}">${esc(r.result)}</span></td>
      </tr>`).join("");

    return `
      <section class="syn-card">
        <h3>Read-Only Provisioning Plan Preview</h3>
        <p class="syn-muted"><strong>Farm owns device provisioning.</strong> This read-only dry-run previews paths under <code>PUMA_SYNTHETIC</code> on explicitly disposable local emulators (<code>emulator-*</code>) without running any ADB command. <strong>Provisioning is not forensic extraction.</strong></p>
        ${!state.generated?.bundle_id ? `<div class="syn-alert is-error" style="margin-bottom:10px">Generate a bundle first before previewing a plan.</div>` : ""}
        <div class="syn-grid">
          ${devices.length ? `
          <label class="syn-field">Detected virtual emulators
            <select class="syn-select" data-syn-prov-select>
              <option value="">— Choose emulator —</option>
              ${devOpts}
            </select>
          </label>` : ""}
          <label class="syn-field">Target emulator serial
            <input class="syn-input syn-mono" data-syn-prov="serial" value="${esc(state.provTargetSerial)}" placeholder="emulator-5556">
          </label>
          <label class="syn-field">AVD name (optional check)
            <input class="syn-input" data-syn-prov="avd" value="${esc(state.provTargetAvd)}" placeholder="PUMA_Farm_Disposable_01">
          </label>
        </div>
        <div class="syn-checks" style="margin-top:10px">
          <label><input type="checkbox" data-syn-prov-bool="provDisposableConfirmed" ${state.provDisposableConfirmed ? "checked" : ""}> I confirm this emulator is disposable and not a protected or physical device</label>
          <label><input type="checkbox" data-syn-prov-bool="provIncludeVideos" ${state.provIncludeVideos ? "checked" : ""}> Include synthetic AVI video</label>
          <label><input type="checkbox" data-syn-prov-bool="provIncludeVcf" ${state.provIncludeVcf ? "checked" : ""}> Include synthetic contacts (.vcf)</label>
          <label><input type="checkbox" data-syn-prov-bool="provIncludeContentContacts" ${state.provIncludeContentContacts ? "checked" : ""}> Include contacts provider insert (opt-in)</label>
        </div>
        <div style="margin-top:10px;display:flex;flex-wrap:wrap;gap:8px;align-items:center">
          <button type="button" class="syn-btn syn-btn-primary" data-syn-run-prov-preview ${canPlan && !state.loading ? "" : "disabled"}>Preview Dry-Run Plan</button>
          ${onOpenFarm ? `<button type="button" class="syn-btn" data-syn-open-farm>Open Farm Populate &amp; Prepare</button>` : ""}
        </div>
      </section>

      ${plan ? `
      <section class="syn-card">
        <h3>Dry-Run Plan (${esc(plural((plan.resources || []).length, "resource"))})</h3>
        <div class="syn-muted" style="margin-bottom:8px">Target: <span class="syn-mono">${esc(plan.target_environment?.serial)}</span> · Dry-run: <strong>${esc(plan.dry_run)}</strong> · Forensic extraction claim: <strong>${esc(plan.provisioning_is_forensic_extraction)}</strong></div>
        <div class="syn-table-wrap">
          <table class="syn-table">
            <thead><tr><th>ID</th><th>Type</th><th>Destination</th><th>Method</th><th>SHA-256</th><th>Result</th></tr></thead>
            <tbody>${planRows}</tbody>
          </table>
        </div>
      </section>` : ""}
    `;
  }

  function renderImportTab() {
    const kindOpts = IMPORT_KINDS.map((k) =>
      `<option value="${esc(k.id)}" ${k.id === state.importKind ? "selected" : ""}>${esc(k.label)}</option>`
    ).join("");
    const ds = state.importedDataset;
    let resultHtml = "";

    if (ds) {
      const items = Array.isArray(ds.items) ? ds.items : (Array.isArray(ds.imported_items) ? ds.imported_items : []);
      const suggested = Array.isArray(ds.suggested_actions) ? ds.suggested_actions : [];
      const warnings = Array.isArray(ds.warnings) ? ds.warnings : [];
      const msgCount = items.filter((it) => it?.record_kind === "conversation_message").length;
      const mediaCount = items.filter((it) => it?.record_kind === "media_file").length;
      const personaSet = new Set();
      for (const it of items) {
        const s = it?.normalised?.sender;
        const r = it?.normalised?.recipient;
        if (s) personaSet.add(String(s));
        if (r) personaSet.add(String(r));
      }
      const { automated, unsupported } = analyseSuggestedActions(suggested);
      const manifestDigest = String(ds.manifest?.content_digest_sha256 || ds.manifest_sha256 || "").trim();
      const detectedKind = String(ds.detected_kind || ds.manifest?.metadata?.detected_kind || state.importKind || "auto");

      const unsupportedItems = unsupported.map((a) => ({
        app_id: a.app_id || "unmapped",
        action_id: a.action_id || "unknown",
        label: a.label || a.source_item_id || "Imported item",
      }));
      const hasMediaWithoutAction = mediaCount > 0 && suggested.length === 0;

      const unsupportedHtml = (unsupportedItems.length || hasMediaWithoutAction) ? `
        <div class="syn-alert is-warn" role="note" style="margin-top:8px">
          <strong>Unsupported automated action mapping</strong>
          <ul class="syn-callout-list">
            ${unsupportedItems.slice(0, 8).map((u) =>
              `<li><span class="syn-mono">${esc(u.app_id)}.${esc(u.action_id)}</span> (${esc(u.label)}) — no automated app action in Canvas; use a <strong>Manual checkpoint</strong> or <strong>Farm Populate</strong> instead.</li>`
            ).join("")}
            ${unsupportedItems.length > 8 ? `<li>…and ${esc(plural(unsupportedItems.length - 8, "further unmapped action"))}.</li>` : ""}
            ${hasMediaWithoutAction ? `<li>${esc(plural(mediaCount, "media file"))} imported with origin <strong>User-supplied</strong> — no automated app action maps raw media directly; use <strong>Farm Populate</strong> to stage onto a disposable emulator.</li>` : ""}
          </ul>
          ${unsupportedItems.length ? `
          <label style="display:inline-flex;align-items:center;gap:6px;margin-top:8px;font-size:11.5px;cursor:pointer">
            <input type="checkbox" data-syn-imp-bool="importIncludeManualForUnsupported" ${state.importIncludeManualForUnsupported ? "checked" : ""}>
            Insert unmapped items as editable Manual checkpoints (so nothing is dropped silently)
          </label>` : ""}
        </div>` : "";

      const warningsHtml = warnings.length ? `
        <div class="syn-alert is-warn" style="margin-top:8px">
          <strong>${esc(plural(warnings.length, "import warning"))}</strong>
          <ul class="syn-callout-list">
            ${warnings.slice(0, 8).map((w) => {
              const msg = typeof w === "string" ? w : String(w?.message || w?.code || "Warning");
              const rowInfo = w && typeof w === "object" && w.row_index !== undefined ? ` (row ${esc(w.row_index)})` : "";
              return `<li>${esc(msg)}${rowInfo}</li>`;
            }).join("")}
            ${warnings.length > 8 ? `<li>…and ${esc(plural(warnings.length - 8, "further warning"))}.</li>` : ""}
          </ul>
        </div>` : "";

      const previewRows = items.slice(0, 12).map((it) => {
        const norm = it?.normalised || {};
        const detailText = it?.record_kind === "media_file"
          ? `${it.original_filename || it.relative_path || "media"} (${it.byte_size ?? 0} bytes)`
          : [norm.sender && norm.recipient ? `${norm.sender} → ${norm.recipient}` : "", norm.body || norm.url || JSON.stringify(it?.raw_row || {}).slice(0, 120)]
              .filter(Boolean).join(" · ");
        return `
          <tr>
            <td><span class="syn-mono">${esc(it.item_id || "—")}</span></td>
            <td>${esc(String(it.record_kind || "record").replaceAll("_", " "))}</td>
            <td><span class="syn-pill is-user">User-supplied</span></td>
            <td style="max-width:340px;overflow-wrap:anywhere">${esc(String(detailText || "").slice(0, 180))}</td>
          </tr>`;
      }).join("");

      resultHtml = `
        <section class="syn-card">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;margin-bottom:8px">
            <h3 style="margin:0">Imported Dataset Preview</h3>
            <div class="syn-stats">
              <span class="syn-pill is-user" title="User-supplied content is never relabelled as generated">Origin: User-supplied</span>
              <span class="syn-pill">${esc(detectedKind.toUpperCase())}</span>
            </div>
          </div>
          <div class="syn-stats" style="margin-bottom:6px">
            <span class="syn-pill">${esc(plural(personaSet.size, "persona"))}</span>
            <span class="syn-pill">${esc(plural(msgCount, "message"))}</span>
            <span class="syn-pill">${esc(plural(mediaCount, "media file"))}</span>
            <span class="syn-pill">${esc(plural(items.length, "item"))}</span>
            <span class="syn-pill is-good">${esc(plural(automated.length, "mapped action"))}</span>
            ${unsupported.length ? `<span class="syn-pill is-warn">${esc(plural(unsupported.length, "unsupported action"))}</span>` : ""}
            ${warnings.length ? `<span class="syn-pill is-warn">${esc(plural(warnings.length, "warning"))}</span>` : ""}
          </div>
          ${manifestDigest ? `<div class="syn-muted">Manifest digest SHA-256: <span class="syn-mono" title="${esc(manifestDigest)}">${esc(manifestDigest.slice(0, 16))}…${esc(manifestDigest.slice(-8))}</span></div>` : ""}
          ${unsupportedHtml}
          ${warningsHtml}
          ${previewRows ? `
          <div class="syn-table-wrap" style="margin-top:10px">
            <table class="syn-table">
              <thead><tr><th>ID</th><th>Kind</th><th>Origin</th><th>Preview (first ${Math.min(12, items.length)} of ${esc(items.length)})</th></tr></thead>
              <tbody>${previewRows}</tbody>
            </table>
          </div>` : `<div class="syn-muted" style="margin-top:8px">No records were extracted from this source.</div>`}
        </section>
      `;
    }

    return `
      <section class="syn-card">
        <h3>Import User-Supplied Dataset <span class="syn-pill is-user" style="margin-left:6px">User-supplied</span></h3>
        <p class="syn-muted" style="margin:0 0 10px">Load a local CSV, JSON, JSONL, plain text, or media file/folder. Imported records are strictly tagged <strong>User-supplied</strong> (never <em>Generated</em>) and importing never selects or modifies connected devices.</p>
        <div class="syn-grid-2">
          <label class="syn-field syn-field-wide">Local file or folder path
            <input class="syn-input syn-mono" data-syn-imp="importPath" value="${esc(state.importPath)}" placeholder="C:\\Data\\messages.csv">
          </label>
          <label class="syn-field">Dataset kind
            <select class="syn-select" data-syn-imp="importKind">${kindOpts}</select>
          </label>
          <label class="syn-field">Target role
            <input class="syn-input syn-mono" data-syn-imp="importTargetRole" value="${esc(state.importTargetRole)}" placeholder="device_a">
          </label>
        </div>
        <div class="syn-checks" style="margin-top:10px">
          <label><input type="checkbox" data-syn-imp-bool="importCopyFiles" ${state.importCopyFiles ? "checked" : ""}> Copy source files into dataset folder</label>
        </div>
        <div style="margin-top:10px;display:flex;flex-wrap:wrap;gap:8px;align-items:center">
          <button type="button" class="syn-btn syn-btn-primary" data-syn-run-import-dataset ${!state.loading && state.importPath.trim() ? "" : "disabled"}>${state.loading ? "Importing…" : "Import Dataset"}</button>
          ${onOpenFarm ? `<button type="button" class="syn-btn" data-syn-open-farm>Open Farm Populate…</button>` : ""}
        </div>
      </section>
      ${resultHtml}
    `;
  }

  function render() {
    if (!state.open || typeof document === "undefined") {
      if (backdropEl) {
        backdropEl.remove();
        backdropEl = null;
      }
      return;
    }
    injectStyles();
    if (!backdropEl) {
      backdropEl = document.createElement("div");
      backdropEl.className = "syn-backdrop";
      backdropEl.setAttribute("data-syn-backdrop", "1");
      document.body.appendChild(backdropEl);
      backdropEl.addEventListener("click", handleClick);
      backdropEl.addEventListener("input", handleInput);
      backdropEl.addEventListener("change", handleChange);
    }

    const isImport = state.mode === "import";
    const sourceLabel = humaniseSourceContext(state.sourceContext);
    const bodyContent = isImport
      ? renderImportTab()
      : (state.tab === "preview"
        ? renderPreviewTab()
        : state.tab === "provision"
          ? renderProvisionTab()
          : renderConfigureTab());

    const canImportScenario = Boolean(state.generated?.synthetic_import_bundle && !state.loading);
    const canInsertGenerated = Boolean(onInsertActions && (state.generated?.canvas_scenario?.nodes || []).length && !state.loading);

    const ds = state.importedDataset;
    const dsSuggested = Array.isArray(ds?.suggested_actions) ? ds.suggested_actions : [];
    const dsAnalysis = analyseSuggestedActions(dsSuggested);
    const insertableImportedCount = dsAnalysis.automated.length + (state.importIncludeManualForUnsupported ? dsAnalysis.unsupported.length : 0);
    const canInsertImported = Boolean(onInsertActions && insertableImportedCount > 0 && !state.loading);

    const subNavHtml = isImport ? "" : `
      <div class="syn-subnav" role="group" aria-label="Generate view">
        <button type="button" class="syn-subtab ${state.tab === "configure" ? "is-active" : ""}" data-syn-tab="configure">Configure</button>
        <button type="button" class="syn-subtab ${state.tab === "preview" ? "is-active" : ""}" data-syn-tab="preview">Preview${state.generated ? " ✓" : ""}</button>
        <button type="button" class="syn-subtab ${state.tab === "provision" ? "is-active" : ""}" data-syn-tab="provision">Dry-Run Plan</button>
      </div>`;

    const footActionsHtml = isImport ? `
      <div class="syn-actions">
        <button type="button" class="syn-btn" data-syn-clear-import ${state.loading || !ds ? "disabled" : ""}>Clear Preview</button>
      </div>
      <div class="syn-actions">
        <button type="button" class="syn-btn syn-btn-primary" data-syn-insert-imported ${canInsertImported ? "" : "disabled"}>Add ${insertableImportedCount ? `${esc(plural(insertableImportedCount, "Action"))} ` : "Actions "}to Canvas</button>
        <button type="button" class="syn-btn" data-syn-close>Close</button>
      </div>` : `
      <div class="syn-actions">
        <button type="button" class="syn-btn" data-syn-reset ${state.loading ? "disabled" : ""}>Reset Defaults</button>
      </div>
      <div class="syn-actions">
        <button type="button" class="syn-btn syn-btn-primary" data-syn-generate ${state.loading ? "disabled" : ""}>${state.loading ? "Working…" : "Generate Preview"}</button>
        ${onInsertActions ? `<button type="button" class="syn-btn" data-syn-insert-generated ${canInsertGenerated ? "" : "disabled"}>Add Actions to Plan</button>` : ""}
        <button type="button" class="syn-btn" data-syn-import ${canImportScenario ? "" : "disabled"}>Open as New Scenario</button>
        <button type="button" class="syn-btn" data-syn-close>Close</button>
      </div>`;

    backdropEl.innerHTML = `
      <div class="syn-drawer" role="dialog" aria-modal="true" aria-label="Generate or Import Content">
        <div class="syn-head">
          <div>
            <h2>Generate / Import Content</h2>
            <div class="syn-muted">Offline local fixtures &amp; user-supplied datasets (zero AI, zero cloud)${sourceLabel ? ` · Opened from ${esc(sourceLabel)}` : ""}</div>
          </div>
          <button type="button" class="syn-btn syn-btn-xs" data-syn-close aria-label="Close Generate or Import drawer">Close</button>
        </div>
        <div class="syn-banner ${isImport ? "is-import" : ""}">
          ${isImport
            ? "USER-SUPPLIED DATASET · Origin: User-supplied (never relabelled as Generated) · Never modifies connected devices"
            : "SYNTHETIC TEST FIXTURE — NOT REAL DATA · Never selects or modifies connected devices (Farm owns provisioning)"}
        </div>
        <div class="syn-tabs" role="tablist" aria-label="Content mode">
          <div class="syn-tab-group">
            <button type="button" role="tab" aria-selected="${!isImport}" class="syn-tab ${!isImport ? "is-active" : ""}" data-syn-mode="generate">Generate Content</button>
            <button type="button" role="tab" aria-selected="${isImport}" class="syn-tab ${isImport ? "is-active" : ""}" data-syn-mode="import">Import Dataset</button>
          </div>
          ${subNavHtml}
        </div>
        <div class="syn-body">
          ${state.error ? `<div class="syn-alert is-error" role="alert">${esc(state.error)}</div>` : ""}
          ${state.notice ? `<div class="syn-alert is-ok" role="status">${esc(state.notice)}</div>` : ""}
          ${bodyContent}
        </div>
        <div class="syn-foot">
          <div class="syn-undo-note">
            <strong>Safe Undo / Redo:</strong> Adding actions inserts ordinary editable steps into your current Canvas plan. Press <kbd>Ctrl+Z</kbd> to undo or <kbd>Ctrl+Y</kbd> to redo. Opening a generated bundle as a new scenario starts a separate draft.
          </div>
          <div class="syn-foot-row">
            ${footActionsHtml}
          </div>
        </div>
      </div>
    `;
  }

  async function runGenerate() {
    state.loading = true;
    state.error = "";
    state.notice = "";
    render();
    try {
      const cfg = ensureConfig();
      const result = await fetchJson(`${apiBase}/generate`, {
        method: "POST",
        body: JSON.stringify({ config: cfg }),
      });
      state.generated = result;
      state.provisionPlan = null;
      if (result?.attribution_layers) {
        state.attributionLayers = result.attribution_layers;
      }
      state.mode = "generate";
      state.tab = "preview";
      state.notice = `Generated deterministic bundle (${result.bundle_id || "preview ready"}). No devices were selected or modified.`;
    } catch (err) {
      state.error = err.message || "Generation failed.";
    } finally {
      state.loading = false;
      render();
    }
  }

  async function runImportDataset() {
    const inputPath = state.importPath.trim();
    if (!inputPath) {
      state.error = "Enter a local CSV, JSON, JSONL, text, or media path.";
      render();
      return;
    }
    state.loading = true;
    state.error = "";
    state.notice = "";
    render();
    try {
      const result = await fetchJson(importDatasetUrl, {
        method: "POST",
        body: JSON.stringify({
          input_path: inputPath,
          kind: state.importKind || "auto",
          copy_files: state.importCopyFiles === true,
          target_role: state.importTargetRole.trim() || "device_a",
        }),
      });
      state.importedDataset = result;
      const items = Array.isArray(result?.items) ? result.items : (Array.isArray(result?.imported_items) ? result.imported_items : []);
      state.notice = `Imported ${plural(items.length, "item")} with origin User-supplied. No devices were selected or modified.`;
    } catch (err) {
      state.error = err.message || "Dataset import failed.";
    } finally {
      state.loading = false;
      render();
    }
  }

  async function runImport() {
    if (!state.generated?.synthetic_import_bundle) return;
    state.loading = true;
    state.error = "";
    state.notice = "";
    render();
    try {
      const result = await fetchJson(importUrl, {
        method: "POST",
        body: JSON.stringify(state.generated.synthetic_import_bundle),
      });
      if (onScenarioImported) {
        state.notice = "";
        state.loading = false;
        close();
        onScenarioImported(result);
        return;
      }
      state.notice = `Opened scenario "${result?.scenario?.name || "Generated Scenario"}" in Canvas.`;
    } catch (err) {
      state.error = err.message || "Opening scenario in Canvas failed.";
    } finally {
      state.loading = false;
      render();
    }
  }

  function runInsertGeneratedActions() {
    const nodes = Array.isArray(state.generated?.canvas_scenario?.nodes) ? state.generated.canvas_scenario.nodes : [];
    if (!nodes.length || !onInsertActions) return;
    const specs = nodes.map((n) => ({
      app_id: n.app_id || "",
      action_id: n.action_id || "",
      label: n.label || "",
      inputs: n.inputs && typeof n.inputs === "object" ? { ...n.inputs } : {},
      source_item_id: n.id || "",
      content_origin: "generated",
      as_manual_if_unsupported: true,
    }));
    close();
    onInsertActions(specs, {
      content_origin: "generated",
      bundle_id: state.generated?.bundle_id || "",
    });
  }

  function runInsertImportedActions() {
    const ds = state.importedDataset;
    if (!ds || !onInsertActions) return;
    const suggested = Array.isArray(ds.suggested_actions) ? ds.suggested_actions : [];
    const { automated, unsupported } = analyseSuggestedActions(suggested);
    const chosen = state.importIncludeManualForUnsupported ? [...automated, ...unsupported] : [...automated];
    if (!chosen.length) {
      state.error = "No mapped actions selected to add to Canvas. Tick the Manual checkpoint option or use Farm Populate for media files.";
      render();
      return;
    }
    const specs = chosen.map((a) => ({
      app_id: a.app_id || "",
      action_id: a.action_id || "",
      label: a.label || "",
      inputs: a.inputs && typeof a.inputs === "object" ? { ...a.inputs } : {},
      source_item_id: a.source_item_id || a.action_intent_id || "",
      content_origin: "user_supplied",
      as_manual_if_unsupported: state.importIncludeManualForUnsupported,
    }));
    close();
    onInsertActions(specs, {
      content_origin: "user_supplied",
      source_path: ds.source_path || state.importPath.trim(),
    });
  }

  async function runProvisionPreview() {
    if (!state.generated?.bundle_id) return;
    state.loading = true;
    state.error = "";
    state.notice = "";
    render();
    try {
      const res = await fetchJson(`${apiBase}/provision-preview`, {
        method: "POST",
        body: JSON.stringify({
          bundle_id: state.generated.bundle_id,
          target: {
            serial: state.provTargetSerial.trim(),
            avd_name: state.provTargetAvd.trim(),
            disposable: state.provDisposableConfirmed === true,
            environment_kind: "virtual",
          },
          include_videos: state.provIncludeVideos,
          include_vcf: state.provIncludeVcf,
          include_content_provider_contacts: state.provIncludeContentContacts,
        }),
      });
      state.provisionPlan = res.manifest || null;
      state.notice = "Dry-run plan preview ready (no ADB commands were executed).";
    } catch (err) {
      state.error = err.message || "Plan preview failed.";
    } finally {
      state.loading = false;
      render();
    }
  }

  function handleClick(ev) {
    const target = ev.target;
    if (!(target instanceof Element)) return;
    if (target.hasAttribute("data-syn-backdrop") || target.closest("[data-syn-close]")) {
      close();
      return;
    }
    if (target.closest("[data-syn-open-farm]")) {
      close();
      onOpenFarm?.();
      return;
    }
    const modeBtn = target.closest("[data-syn-mode]");
    if (modeBtn) {
      state.mode = modeBtn.getAttribute("data-syn-mode") === "import" ? "import" : "generate";
      state.error = "";
      state.notice = "";
      render();
      return;
    }
    const tabBtn = target.closest("[data-syn-tab]");
    if (tabBtn) {
      state.mode = "generate";
      state.tab = tabBtn.getAttribute("data-syn-tab") || "configure";
      render();
      return;
    }
    if (target.closest("[data-syn-reset]")) {
      state.error = "";
      state.notice = "Reset to default fictional configuration.";
      state.generated = null;
      state.provisionPlan = null;
      if (state.defaults) {
        state.config = cloneJson(state.defaults);
        render();
      } else {
        loadDefaults();
      }
      return;
    }
    if (target.closest("[data-syn-clear-import]")) {
      state.importedDataset = null;
      state.error = "";
      state.notice = "";
      render();
      return;
    }
    if (target.closest("[data-syn-generate]")) {
      runGenerate();
      return;
    }
    if (target.closest("[data-syn-run-import-dataset]")) {
      runImportDataset();
      return;
    }
    if (target.closest("[data-syn-import]")) {
      runImport();
      return;
    }
    if (target.closest("[data-syn-insert-generated]")) {
      runInsertGeneratedActions();
      return;
    }
    if (target.closest("[data-syn-insert-imported]")) {
      runInsertImportedActions();
      return;
    }
    if (target.closest("[data-syn-run-prov-preview]")) {
      runProvisionPreview();
      return;
    }
    if (target.closest("[data-syn-add-p]")) {
      const cfg = ensureConfig();
      const nextNum = (cfg.participants || []).length + 1;
      const pid = `p_${String(nextNum).padStart(2, "0")}`;
      const slot = `contact_${String(nextNum).padStart(2, "0")}`;
      cfg.participants.push({
        persona_id: pid,
        blueprint_slot: slot,
        display_name: `Fixture Contact ${nextNum}`,
        handle: `@contact.${nextNum}.s${Math.abs(cfg.seed || 42)}`,
        role_label: `participant_${String(nextNum).padStart(2, "0")}`,
        bio: "Fictional participant added in content generator.",
        tags: ["synthetic", slot],
        phone_number: `07700 900${String((100 + nextNum) % 1000).padStart(3, "0")}`,
        email: `contact.${nextNum}@example.example`,
        organisation: "Alderney Fixture Co",
        address: { line1: `${nextNum} Example Quay`, town: "Brackenbridge", postcode: `ZZ99 ${(nextNum % 9) + 1}AB`, country: "United Kingdom (Fictional)" },
        vault_reference: null,
        synthetic: true,
      });
      render();
      return;
    }
    const rmP = target.closest("[data-syn-remove-p]");
    if (rmP) {
      const cfg = ensureConfig();
      const idx = Number(rmP.getAttribute("data-syn-remove-p"));
      if (cfg.participants.length > 2 && Number.isInteger(idx)) {
        const [removed] = cfg.participants.splice(idx, 1);
        cfg.relationships = (cfg.relationships || []).filter(
          (e) => e.source_id !== removed.persona_id && e.target_id !== removed.persona_id
        );
        if (!cfg.relationships.length && cfg.participants.length >= 2) {
          cfg.relationships.push({
            edge_id: "edge_01",
            source_id: cfg.participants[0].persona_id,
            target_id: cfg.participants[1].persona_id,
            relation_type: "colleague",
            established_offset_s: -86400,
            synthetic: true,
          });
        }
        render();
      }
      return;
    }
    if (target.closest("[data-syn-add-r]")) {
      const cfg = ensureConfig();
      if ((cfg.participants || []).length >= 2) {
        const nextNum = (cfg.relationships || []).length + 1;
        cfg.relationships.push({
          edge_id: `edge_${String(nextNum).padStart(2, "0")}`,
          source_id: cfg.participants[0].persona_id,
          target_id: cfg.participants[1].persona_id,
          relation_type: ALLOWED_RELATIONS[(nextNum - 1) % ALLOWED_RELATIONS.length],
          established_offset_s: -86400 * nextNum,
          synthetic: true,
        });
        render();
      }
      return;
    }
    const rmR = target.closest("[data-syn-remove-r]");
    if (rmR) {
      const cfg = ensureConfig();
      const idx = Number(rmR.getAttribute("data-syn-remove-r"));
      if (cfg.relationships.length > 1 && Number.isInteger(idx)) {
        cfg.relationships.splice(idx, 1);
        render();
      }
    }
  }

  function handleInput(ev) {
    const el = ev.target;
    if (!(el instanceof HTMLElement)) return;
    const impKey = el.getAttribute("data-syn-imp");
    if (impKey) {
      state[impKey] = el.value;
      if (impKey === "importPath") {
        const btn = backdropEl?.querySelector("[data-syn-run-import-dataset]");
        if (btn) btn.disabled = state.loading || !state.importPath.trim();
      }
      return;
    }
    const cfg = ensureConfig();
    const cfgKey = el.getAttribute("data-syn-cfg");
    if (cfgKey) {
      const numericKeys = new Set([
        "seed", "message_count", "media_count", "document_count",
        "video_count", "relative_timeline_hours", "brightness_pct",
        "chrome_tab_index", "host_port",
      ]);
      cfg[cfgKey] = numericKeys.has(cfgKey) ? Math.trunc(Number(el.value || 0)) : el.value;
      return;
    }
    const roleKey = el.getAttribute("data-syn-role");
    if (roleKey) {
      if (!cfg.target_devices || !cfg.target_devices.length) {
        cfg.target_devices = [{ role_id: "device_a", label: "Primary Test Device", platform: "android", persona_slot: "alice", serial: "" }];
      }
      cfg.target_devices[0][roleKey] = el.value;
      if (roleKey === "serial") {
        cfg.role_bindings = cfg.role_bindings || {};
        cfg.role_bindings[cfg.target_devices[0].role_id] = el.value.trim();
      }
      return;
    }
    const pIdxAttr = el.getAttribute("data-syn-p-idx");
    if (pIdxAttr !== null) {
      const idx = Number(pIdxAttr);
      const field = el.getAttribute("data-syn-p-field");
      if (cfg.participants[idx] && field) {
        cfg.participants[idx][field] = el.value;
        if (field === "display_name") cfg.participants[idx].exact_display_name = el.value;
      }
      return;
    }
    const provKey = el.getAttribute("data-syn-prov");
    if (provKey === "serial") {
      state.provTargetSerial = el.value;
      const btn = backdropEl?.querySelector("[data-syn-run-prov-preview]");
      if (btn) btn.disabled = !(state.generated?.bundle_id && EMULATOR_SERIAL_RE.test(state.provTargetSerial.trim()) && state.provDisposableConfirmed);
      return;
    }
    if (provKey === "avd") {
      state.provTargetAvd = el.value;
    }
  }

  function handleChange(ev) {
    const el = ev.target;
    if (!(el instanceof HTMLElement)) return;
    const impKey = el.getAttribute("data-syn-imp");
    if (impKey) {
      state[impKey] = el.value;
      return;
    }
    const impBoolKey = el.getAttribute("data-syn-imp-bool");
    if (impBoolKey && el instanceof HTMLInputElement) {
      state[impBoolKey] = el.checked;
      render();
      return;
    }
    const cfg = ensureConfig();
    const appId = el.getAttribute("data-syn-app");
    if (appId && el instanceof HTMLInputElement) {
      const next = new Set(cfg.applications || []);
      if (el.checked) next.add(appId);
      else if (next.size > 1) next.delete(appId);
      else el.checked = true;
      cfg.applications = Array.from(next);
      return;
    }
    const rIdxAttr = el.getAttribute("data-syn-r-idx");
    if (rIdxAttr !== null) {
      const idx = Number(rIdxAttr);
      const field = el.getAttribute("data-syn-r-field");
      if (cfg.relationships[idx] && field) {
        cfg.relationships[idx][field] = el.value;
      }
      return;
    }
    if (el.hasAttribute("data-syn-prov-select")) {
      state.provTargetSerial = el.value;
      const match = (getFarmDevices() || []).find((d) => d.serial === el.value);
      if (match?.avd_name) state.provTargetAvd = match.avd_name;
      render();
      return;
    }
    const boolKey = el.getAttribute("data-syn-prov-bool");
    if (boolKey && el instanceof HTMLInputElement) {
      state[boolKey] = el.checked;
      render();
    }
  }

  function open(initialContext = {}) {
    if (typeof document !== "undefined") {
      lastFocusedEl = document.activeElement;
      document.addEventListener("keydown", onKeyDown);
    }
    state.open = true;
    // Read both sourceContext and source so callers using either key display the subtitle.
    const rawSource = initialContext?.sourceContext ?? initialContext?.source ?? "";
    state.sourceContext = String(rawSource).trim();
    if (initialContext?.mode === "import" || initialContext?.mode === "generate") {
      state.mode = initialContext.mode;
    }
    if (initialContext?.serial && EMULATOR_SERIAL_RE.test(String(initialContext.serial))) {
      state.provTargetSerial = String(initialContext.serial);
    }
    if (initialContext?.avd_name) {
      state.provTargetAvd = String(initialContext.avd_name);
    }
    state.error = "";
    state.notice = "";
    if (!state.config && state.mode === "generate") {
      loadDefaults();
    } else {
      render();
    }
  }

  function close() {
    if (!state.open) return;
    state.open = false;
    if (typeof document !== "undefined") {
      document.removeEventListener("keydown", onKeyDown);
    }
    render();
    if (lastFocusedEl && typeof lastFocusedEl.focus === "function") {
      try { lastFocusedEl.focus(); } catch { /* ignore focus errors */ }
    }
    if (onClose) onClose();
  }

  function destroy() {
    close();
    if (backdropEl) {
      backdropEl.remove();
      backdropEl = null;
    }
  }

  return {
    open,
    close,
    destroy,
    isOpen: () => state.open,
    getState: () => cloneJson({
      open: state.open,
      mode: state.mode,
      tab: state.tab,
      sourceContext: state.sourceContext,
      config: state.config,
      bundle_id: state.generated?.bundle_id || "",
      imported_count: Array.isArray(state.importedDataset?.items)
        ? state.importedDataset.items.length
        : (Array.isArray(state.importedDataset?.imported_items) ? state.importedDataset.imported_items.length : 0),
      provTargetSerial: state.provTargetSerial,
      provDisposableConfirmed: state.provDisposableConfirmed,
    }),
  };
}
