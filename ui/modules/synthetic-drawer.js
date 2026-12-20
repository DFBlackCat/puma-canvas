import { esc as defaultEsc } from "/modules/text.js";

const STYLE_ID = "synth-studio-drawer-styles";
const ALLOWED_RELATIONS = ["colleague", "neighbour", "friend", "contact", "household"];
const ALLOWED_APPS = [
  { id: "settings", label: "Settings (brightness 0–100%)" },
  { id: "google_chrome", label: "Google Chrome (visit HTML brief)" },
  { id: "open_camera", label: "Open Camera (take picture)" },
];

const SAFE_PNG_DATA_URI_RE = /^data:image\/png;base64,[A-Za-z0-9+/=]+$/;
const SAFE_PREVIEW_PATH_RE = /^\/api\/synthetic-studio\/preview\/studio_s\d+_[0-9a-f]{12}\/(?:preview\.html|case_brief\.html)$/;
const EMULATOR_SERIAL_RE = /^emulator-\d{4,5}$/;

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
  width: min(860px, 96vw);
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
.syn-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 14px 18px;
  border-bottom: 1px solid var(--ic-border, #e4e4e7);
  background: var(--ic-surface-subtle, #fafafa);
}
.syn-head h2 { margin: 0; font-size: 16px; color: var(--ic-ink, #09090b); }
.syn-banner {
  padding: 6px 18px;
  font-size: 11px;
  font-weight: 600;
  background: var(--ic-warn-wash, #fff7ed);
  color: var(--ic-warn-ink, #c2410c);
  border-bottom: 1px solid var(--ic-warn-border, #fdba74);
}
.syn-tabs {
  display: flex;
  gap: 4px;
  padding: 8px 18px 0;
  border-bottom: 1px solid var(--ic-border, #e4e4e7);
  background: var(--ic-surface-subtle, #fafafa);
}
.syn-tab {
  border: 1px solid transparent;
  border-bottom: none;
  background: transparent;
  color: var(--ic-text-muted, #52525b);
  padding: 8px 14px;
  border-radius: 6px 6px 0 0;
  cursor: pointer;
  font-weight: 600;
  font-size: 12px;
}
.syn-tab.is-active {
  background: var(--ic-bg, #ffffff);
  color: var(--ic-accent-ink, #1d4ed8);
  border-color: var(--ic-border, #e4e4e7);
  margin-bottom: -1px;
  padding-bottom: 9px;
}
.syn-body {
  flex: 1;
  overflow-y: auto;
  padding: 16px 18px;
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.syn-card {
  border: 1px solid var(--ic-border, #e4e4e7);
  border-radius: var(--ic-r-md, 8px);
  padding: 12px;
  background: var(--ic-surface-subtle, #fafafa);
}
.syn-card h3 { margin: 0 0 8px; font-size: 13px; color: var(--ic-ink, #09090b); }
.syn-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(175px, 1fr));
  gap: 10px;
}
.syn-grid-2 {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}
@media (max-width: 640px) {
  .syn-grid-2 { grid-template-columns: 1fr; }
}
.syn-field { display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: var(--ic-text-secondary, #3f3f46); }
.syn-input, .syn-select {
  border: 1px solid var(--ic-border-control, #94a3b8);
  background: var(--ic-bg, #ffffff);
  color: var(--ic-text, #18181b);
  border-radius: var(--ic-r-sm, 6px);
  padding: 6px 8px;
  font-size: 12px;
  font-family: inherit;
}
.syn-checks { display: flex; flex-wrap: wrap; gap: 12px; font-size: 12px; }
.syn-checks label { display: inline-flex; align-items: center; gap: 6px; cursor: pointer; }
.syn-table-wrap { overflow-x: auto; }
.syn-table { width: 100%; border-collapse: collapse; font-size: 12px; }
.syn-table th, .syn-table td {
  text-align: left;
  padding: 6px 8px;
  border-bottom: 1px solid var(--ic-border, #e4e4e7);
  vertical-align: top;
}
.syn-table th { background: var(--ic-surface-muted, #f4f4f5); font-weight: 600; color: var(--ic-text-secondary, #3f3f46); }
.syn-mono { font-family: var(--ic-font-mono, ui-monospace, SFMono-Regular, Menlo, Consolas, monospace); font-size: 11px; word-break: break-all; }
.syn-muted { color: var(--ic-text-muted, #52525b); font-size: 11px; }
.syn-stats { display: flex; flex-wrap: wrap; gap: 8px; }
.syn-pill {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 3px 9px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 600;
  border: 1px solid var(--ic-border, #e4e4e7);
  background: var(--ic-surface-muted, #f4f4f5);
  color: var(--ic-text, #18181b);
}
.syn-pill.is-info { background: var(--ic-info-wash, #eff6ff); border-color: var(--ic-info-border, #bfdbfe); color: var(--ic-accent-ink, #1d4ed8); }
.syn-pill.is-good { background: var(--ic-good-wash, #f0fdf4); border-color: var(--ic-good-border, #bbf7d0); color: var(--ic-good-ink, #166534); }
.syn-pill.is-warn { background: var(--ic-warn-wash, #fff7ed); border-color: var(--ic-warn-border, #fdba74); color: var(--ic-warn-ink, #c2410c); }
.syn-pill.is-bad { background: var(--ic-bad-wash, #fef2f2); border-color: var(--ic-bad-border, #fecaca); color: var(--ic-bad-ink, #991b1b); }
.syn-thumbs { display: grid; grid-template-columns: repeat(auto-fill, minmax(175px, 1fr)); gap: 10px; }
.syn-thumb img { width: 100%; max-width: 160px; height: auto; border-radius: 6px; border: 1px solid var(--ic-border, #e4e4e7); display: block; margin-bottom: 4px; }
.syn-msg { padding: 8px 10px; border: 1px solid var(--ic-border, #e4e4e7); border-left: 3px solid var(--ic-accent, #1d4ed8); border-radius: 6px; background: var(--ic-bg, #ffffff); margin-bottom: 6px; }
.syn-alert { padding: 8px 12px; border-radius: 6px; font-size: 12px; }
.syn-alert.is-error { background: var(--ic-bad-wash, #fef2f2); border: 1px solid var(--ic-bad-border, #fecaca); color: var(--ic-bad-ink, #991b1b); }
.syn-alert.is-ok { background: var(--ic-good-wash, #f0fdf4); border: 1px solid var(--ic-good-border, #bbf7d0); color: var(--ic-good-ink, #166534); }
.syn-foot {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 12px 18px;
  border-top: 1px solid var(--ic-border, #e4e4e7);
  background: var(--ic-surface-subtle, #fafafa);
}
.syn-actions { display: flex; flex-wrap: wrap; gap: 8px; }
.syn-btn {
  border: 1px solid var(--ic-border-strong, #d4d4d8);
  background: var(--ic-bg, #ffffff);
  color: var(--ic-text, #18181b);
  border-radius: var(--ic-r-sm, 6px);
  padding: 7px 12px;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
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

export function createSyntheticDrawer(deps = {}) {
  const esc = typeof deps.esc === "function" ? deps.esc : defaultEsc;
  const fetchJson = typeof deps.fetchJson === "function" ? deps.fetchJson : defaultFetchJson;
  const apiBase = String(deps.apiBase || "/api/synthetic-studio").replace(/\/+$/, "");
  const importUrl = String(deps.importUrl || "/api/synthetic/import-bundle");
  const getFarmDevices = typeof deps.getFarmDevices === "function" ? deps.getFarmDevices : () => [];
  const onScenarioImported = typeof deps.onScenarioImported === "function" ? deps.onScenarioImported : null;
  const onClose = typeof deps.onClose === "function" ? deps.onClose : null;

  const state = {
    open: false,
    tab: "configure",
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
  };

  let backdropEl = null;
  let lastFocusedEl = null;

  function onKeyDown(ev) {
    if (state.open && ev.key === "Escape") {
      ev.preventDefault();
      close();
    }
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
      state.error = `Could not load studio defaults: ${err.message}`;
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
        <h3>Scenario Parameters</h3>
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
          <label class="syn-field">Optional device binding serial
            <input class="syn-input syn-mono" data-syn-role="serial" value="${esc(primaryRole.serial || "")}" placeholder="emulator-5556">
          </label>
        </div>
        <div style="margin-top:10px">
          <div class="syn-muted" style="margin-bottom:4px">Applications (pinned PUMA 7.1.0 actions)</div>
          <div class="syn-checks">${appChecks}</div>
        </div>
      </section>

      <section class="syn-card">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px">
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
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px">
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
          <p class="syn-muted">Click <strong>Generate Preview</strong> below to build deterministic fictional personas, conversations, PNG media, synthetic AVI video fixtures, documents, and an offline HTML case brief.</p>
        </section>`;
    }
    const counts = gen.manifest?.summary_counts || {};
    const prev = gen.preview || {};
    const layers = gen.attribution_layers || state.attributionLayers || {};
    const briefHref = safePreviewHref(gen.case_brief_local_url);
    const previewHref = safePreviewHref(gen.preview_url);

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
      `<li><span class="syn-mono">${esc(v.filename)}</span> (${esc(v.width)}×${esc(v.height)}, ${esc(v.frame_count)} frames, SHA-256 <span class="syn-mono">${esc(String(v.sha256 || "").slice(0, 16))}…</span>)</li>`
    ).join("");

    const docItems = [...(prev.notes || []), ...(prev.documents || [])].map((d) =>
      `<li><span class="syn-mono">${esc(d.relative_path)}</span> (${esc(d.size_bytes)} bytes, SHA-256 <span class="syn-mono">${esc(String(d.sha256 || "").slice(0, 16))}…</span>)</li>`
    ).join("");

    const sampleMsgs = ((prev.conversations?.threads || []).flatMap((t) => t.messages || [])).slice(0, 8).map((m) => `
      <div class="syn-msg">
        <div class="syn-muted">${esc(m.timestamp_utc)} · ${esc(m.sender_id)} → ${esc(m.recipient_id)}</div>
        <div>${esc(m.body)}</div>
      </div>`).join("");

    return `
      <section class="syn-card">
        <h3>Bundle Summary</h3>
        <div class="syn-stats" style="margin-bottom:8px">
          <span class="syn-pill is-info">Seed ${esc(gen.manifest?.seed)}</span>
          <span class="syn-pill">${esc(counts.participants || 0)} ${(counts.participants || 0) === 1 ? "participant" : "participants"}</span>
          <span class="syn-pill">${esc(counts.relationships || 0)} ${(counts.relationships || 0) === 1 ? "edge" : "edges"}</span>
          <span class="syn-pill">${esc(counts.messages || 0)} ${(counts.messages || 0) === 1 ? "message" : "messages"}</span>
          <span class="syn-pill">${esc(counts.images || 0)} ${(counts.images || 0) === 1 ? "PNG" : "PNGs"}</span>
          <span class="syn-pill">${esc(counts.videos || 0)} ${(counts.videos || 0) === 1 ? "video" : "videos"}</span>
          <span class="syn-pill">${esc(counts.documents || 0)} ${(counts.documents || 0) === 1 ? "doc" : "docs"}</span>
          <span class="syn-pill is-good">${esc((gen.canvas_scenario?.nodes || []).length)} PUMA 7.1.0 ${(gen.canvas_scenario?.nodes || []).length === 1 ? "action" : "actions"}</span>
        </div>
        <div class="syn-muted">Manifest SHA-256: <span class="syn-mono">${esc(gen.manifest_sha256)}</span></div>
        <div class="syn-muted">AVD Loopback Brief URL: <span class="syn-mono">${esc(gen.case_brief_url)}</span></div>
        <div style="margin-top:8px;display:flex;flex-wrap:wrap;gap:8px">
          ${briefHref ? `<a class="syn-btn syn-btn-xs" href="${esc(briefHref)}" target="_blank" rel="noopener">Open Case Brief HTML</a>` : ""}
          ${previewHref ? `<a class="syn-btn syn-btn-xs" href="${esc(previewHref)}" target="_blank" rel="noopener">Open Full Offline Preview</a>` : ""}
        </div>
      </section>

      <section class="syn-card">
        <h3>Dual Attribution Layers</h3>
        <div class="syn-grid">${layerCards}</div>
      </section>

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
        <h3>Controlled Disposable Provisioning Preview</h3>
        <p class="syn-muted">Provisioning is strictly restricted to explicitly disposable local emulators (<code>emulator-*</code>) and <code>PUMA_SYNTHETIC</code> directories. <strong>Provisioning is not forensic extraction</strong> and never conceals synthetic origin.</p>
        ${!state.generated?.bundle_id ? `<div class="syn-alert is-error" style="margin-bottom:10px">Generate a bundle first before previewing provisioning.</div>` : ""}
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
        <div style="margin-top:10px">
          <button type="button" class="syn-btn syn-btn-primary" data-syn-run-prov-preview ${canPlan && !state.loading ? "" : "disabled"}>Preview Provisioning Plan (Dry-Run)</button>
        </div>
      </section>

      ${plan ? `
      <section class="syn-card">
        <h3>Dry-Run Plan (${esc((plan.resources || []).length)} resources)</h3>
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

    const tabContent =
      state.tab === "preview" ? renderPreviewTab() :
      state.tab === "provision" ? renderProvisionTab() :
      renderConfigureTab();

    const canImport = Boolean(state.generated?.synthetic_import_bundle && !state.loading);

    backdropEl.innerHTML = `
      <div class="syn-drawer" role="dialog" aria-modal="true" aria-label="Synthetic Studio">
        <div class="syn-head">
          <div>
            <h2>Synthetic Studio</h2>
            <div class="syn-muted">Offline deterministic generator (zero AI, zero cloud)${state.sourceContext ? ` · Opened from ${esc(state.sourceContext)}` : ""}</div>
          </div>
          <button type="button" class="syn-btn syn-btn-xs" data-syn-close aria-label="Close Synthetic Studio">Close</button>
        </div>
        <div class="syn-banner">SYNTHETIC TEST FIXTURE — NOT REAL DATA · Provisioning is distinct from forensic extraction</div>
        <div class="syn-tabs" role="tablist">
          <button type="button" role="tab" aria-selected="${state.tab === "configure"}" class="syn-tab ${state.tab === "configure" ? "is-active" : ""}" data-syn-tab="configure">Configure</button>
          <button type="button" role="tab" aria-selected="${state.tab === "preview"}" class="syn-tab ${state.tab === "preview" ? "is-active" : ""}" data-syn-tab="preview">Preview${state.generated ? " ✓" : ""}</button>
          <button type="button" role="tab" aria-selected="${state.tab === "provision"}" class="syn-tab ${state.tab === "provision" ? "is-active" : ""}" data-syn-tab="provision">Provision Preview</button>
        </div>
        <div class="syn-body">
          ${state.error ? `<div class="syn-alert is-error" role="alert">${esc(state.error)}</div>` : ""}
          ${state.notice ? `<div class="syn-alert is-ok" role="status">${esc(state.notice)}</div>` : ""}
          ${tabContent}
        </div>
        <div class="syn-foot">
          <div class="syn-actions">
            <button type="button" class="syn-btn" data-syn-reset ${state.loading ? "disabled" : ""}>Reset Defaults</button>
          </div>
          <div class="syn-actions">
            <button type="button" class="syn-btn syn-btn-primary" data-syn-generate ${state.loading ? "disabled" : ""}>${state.loading ? "Working…" : "Generate Preview"}</button>
            <button type="button" class="syn-btn" data-syn-import ${canImport ? "" : "disabled"}>Import to Canvas</button>
            <button type="button" class="syn-btn" data-syn-close>Close</button>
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
      state.tab = "preview";
      state.notice = `Generated deterministic bundle (${result.bundle_id || "preview ready"}).`;
    } catch (err) {
      state.error = err.message || "Generation failed.";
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
      const importedMsg = `Imported editable scenario "${result?.scenario?.name || "Synthetic Scenario"}" into Canvas.`;
      if (onScenarioImported) {
        state.notice = "";
        state.loading = false;
        close();
        onScenarioImported(result);
        return;
      }
      state.notice = importedMsg;
    } catch (err) {
      state.error = err.message || "Import to Canvas failed.";
    } finally {
      state.loading = false;
      render();
    }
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
      state.notice = "Dry-run provisioning preview ready (no ADB commands were executed).";
    } catch (err) {
      state.error = err.message || "Provision preview failed.";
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
    const tabBtn = target.closest("[data-syn-tab]");
    if (tabBtn) {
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
    if (target.closest("[data-syn-generate]")) {
      runGenerate();
      return;
    }
    if (target.closest("[data-syn-import]")) {
      runImport();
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
        bio: "Fictional participant added in Synthetic Studio.",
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
    state.sourceContext = String(initialContext.source || "");
    if (initialContext.serial && EMULATOR_SERIAL_RE.test(String(initialContext.serial))) {
      state.provTargetSerial = String(initialContext.serial);
    }
    if (initialContext.avd_name) {
      state.provTargetAvd = String(initialContext.avd_name);
    }
    state.error = "";
    state.notice = "";
    if (!state.config) {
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
      tab: state.tab,
      config: state.config,
      bundle_id: state.generated?.bundle_id || "",
      provTargetSerial: state.provTargetSerial,
      provDisposableConfirmed: state.provDisposableConfirmed,
    }),
  };
}
