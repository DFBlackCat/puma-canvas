/**
 * PUMA Canvas × OpenVAL Journal — Single Calm Slim Bar (#ov-bar-1)
 * Chrome budget: 46px (#ov-bar-1); #ov-bar-2 is permanently hidden (0px).
 * Zero wrapping, zero clipping at 1366×768 and 1920×1080.
 * Pure ESM module with zero side effects on import.
 */

import { loadRecentFilters, MAX_RECENT_FILTERS } from "./shell.js";

function asArray(val) {
  return Array.isArray(val) ? val : [];
}

function defaultEsc(v) {
  return String(v ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

/**
 * Render the single slim toolbar (#ov-bar-1, 46px):
 *   Left: Sidebar toggle · Session/Run context dropdown (+ live dot & Stop when recording)
 *         · Search input (/ hint) · Filters ▾ (+ Reset when active)
 *   Right: + Add note · Export · Inspector · View ▾
 */
export function renderBarOne({
  esc = defaultEsc,
  el,
  activeSession = null,
  activeRun = null,
  sessions = [],
  runs = [],
  filters = {},
  summary = {},
  treeOpen = false,
  inspectorOpen = false,
  exportOpen = false,
  settingsOpen = false,
  filtersOpen = false,
  whereOpen = false,
  whereApplied = false,
  quickRecordOpen = false,
  liveUpdating = false,
  streaming = false,
  refreshing = false,
  activeFilterCount = 0,
  searchValue = "",
} = {}) {
  if (!el) return;

  const flt = filters || {};
  const sessList = asArray(sessions);
  const runList = asArray(runs);
  const live = activeSession || null;
  const sessionTitle = live ? (live.name || live.id || "Live session") : "";
  const runTitle = activeRun ? (activeRun.scenario_name || activeRun.name || activeRun.id || "") : "";
  const totalCount = Number(summary?.total || 0);
  const fltCount = Math.max(0, Number(activeFilterCount || 0));

  const srVal = flt.session_id
    ? `sess:${flt.session_id}`
    : (flt.scenario_run_id ? `run:${flt.scenario_run_id}` : "");

  const ctxTitle = live
    ? `Recording: ${sessionTitle}${runTitle ? ` · Run: ${runTitle}` : ""}`
    : (runTitle ? `Run: ${runTitle}` : "Choose session or run context");

  const effectiveSearch = searchValue !== undefined && searchValue !== null ? searchValue : (flt.search || "");

  const searchFocused = typeof document !== "undefined" && document.activeElement?.id === "ov-flt-search";
  const prevCaretStart = searchFocused ? document.activeElement.selectionStart : null;
  const prevCaretEnd = searchFocused ? document.activeElement.selectionEnd : null;

  const isStreaming = Boolean(liveUpdating || streaming);
  const sidebarIconSvg = `<svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="2" y="2.5" width="12" height="11" rx="2"/><path d="M6 2.5v11"/></svg>`;
  const refreshIconSvg = `<svg width="13" height="13" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M13.5 8a5.5 5.5 0 1 1-1.6-3.9L13.5 5.5"/><path d="M13.5 2.5v3h-3"/></svg>`;
  const inspectorIconSvg = `<svg width="13" height="13" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="2" y="2.5" width="12" height="11" rx="2"/><path d="M10 2.5v11"/></svg>`;
  const viewIconSvg = `<svg width="12" height="12" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" aria-hidden="true"><path d="M2 4h8M13 4h1M2 8h2M7 8h7M2 12h6M11 12h3"/><circle cx="11.5" cy="4" r="1.5"/><circle cx="5.5" cy="8" r="1.5"/><circle cx="9.5" cy="12" r="1.5"/></svg>`;

  el.innerHTML = `
    <div class="ov-bar-1-left">
      <button type="button" class="ov-btn ov-icon-btn${treeOpen ? " is-active" : ""}" data-ov-action="toggle-tree" aria-pressed="${treeOpen ? "true" : "false"}" aria-label="Show or hide sessions sidebar" title="Show or hide sessions sidebar">${sidebarIconSvg}</button>

      <select class="ov-select ov-ctx-select" id="ov-ctx-select" aria-label="Session or run context" title="${esc(ctxTitle)}">
        <option value="">All entries (${totalCount})</option>
        ${sessList.length ? `<optgroup label="Recording sessions">${sessList.map((s) => {
          const sid = String(s?.id ?? "");
          const lbl = s?.name || sid;
          const isRec = s?.status === "recording";
          return `<option value="sess:${esc(sid)}"${srVal === `sess:${sid}` ? " selected" : ""}>${isRec ? "● " : ""}${esc(lbl)}</option>`;
        }).join("")}</optgroup>` : ""}
        ${runList.length ? `<optgroup label="Standalone runs">${runList.map((r) => {
          const rid = String(r?.id ?? "");
          const lbl = r?.scenario_name || r?.name || rid;
          return `<option value="run:${esc(rid)}"${srVal === `run:${rid}` ? " selected" : ""}>${esc(lbl)}</option>`;
        }).join("")}</optgroup>` : ""}
      </select>

      ${live ? `
        <span class="ov-live-dot" title="Recording active: ${esc(sessionTitle)}" aria-hidden="true"></span>
        <button type="button" class="ov-btn ov-btn-live" data-ov-action="stop-session" title="Stop active recording session">Stop</button>
      ` : ""}

      <div class="ov-search-wrap">
        <input class="ov-input" id="ov-flt-search" type="search" value="${esc(effectiveSearch)}" placeholder="Search…" aria-label="Search journal entries">
        <span class="ov-kbd ov-search-kbd" aria-hidden="true">/</span>
      </div>

      <button type="button" class="ov-btn${filtersOpen || fltCount > 0 ? " is-active" : ""}" id="ov-filters-btn" data-ov-action="toggle-filters-pop" aria-haspopup="dialog" aria-expanded="${filtersOpen ? "true" : "false"}">Filters${fltCount > 0 ? ` (${fltCount})` : ""} ▾</button>
      <button type="button" class="ov-btn ov-where-toggle-btn${whereOpen || whereApplied ? " is-active" : ""}" id="ov-where-btn" data-ov-action="toggle-where" aria-pressed="${whereOpen ? "true" : "false"}" aria-expanded="${whereOpen ? "true" : "false"}" aria-controls="ov-where-drawer" title="Toggle filter query bar (WHERE)">WHERE</button>
      ${fltCount > 0 ? `<button type="button" class="ov-btn ov-btn-reset" id="ov-reset-filters-btn" data-ov-action="reset-filters" title="Reset all filters">Reset</button>` : ""}
    </div>

    <div class="ov-bar-1-right">
      <button type="button" class="ov-btn ov-refresh-btn${isStreaming ? " is-live-updating" : ""}${refreshing ? " is-refreshing" : ""}" id="ov-refresh-btn" data-ov-action="refresh" title="${esc(isStreaming ? "Refresh journal (Canvas run updates streaming)" : "Refresh journal")}" aria-label="Refresh journal">${refreshIconSvg}<span>Refresh</span>${isStreaming ? '<span class="ov-refresh-live-dot" aria-hidden="true"></span>' : ""}</button>
      <button type="button" class="ov-btn ov-btn-primary${quickRecordOpen ? " is-active" : ""}" id="ov-record-activity-btn" data-ov-action="toggle-quick-record" aria-pressed="${quickRecordOpen ? "true" : "false"}" title="Quick record manual activity (Shift+M)">Record activity</button>
      <button type="button" class="ov-btn${exportOpen ? " is-active" : ""}" data-ov-action="toggle-export" aria-pressed="${exportOpen ? "true" : "false"}">Export</button>
      <button type="button" class="ov-btn${inspectorOpen ? " is-active" : ""}" data-ov-action="toggle-inspector" aria-pressed="${inspectorOpen ? "true" : "false"}" title="Show or hide entry inspector (\\)">${inspectorIconSvg}<span>Inspector</span></button>
      <button type="button" class="ov-btn${settingsOpen ? " is-active" : ""}" data-ov-action="toggle-settings" aria-expanded="${settingsOpen ? "true" : "false"}" title="View, layout, and display options">${viewIconSvg}<span>View ▾</span></button>
    </div>
  `;

  if (searchFocused) {
    const sEl = el.querySelector("#ov-flt-search");
    if (sEl) {
      sEl.focus();
      const start = typeof prevCaretStart === "number" ? prevCaretStart : sEl.value.length;
      const end = typeof prevCaretEnd === "number" ? prevCaretEnd : start;
      try {
        sEl.setSelectionRange(start, end);
      } catch {
        // Ignore if input type rejects selection range
      }
    }
  }
}

const DEFAULT_FILTER_OUTCOMES = [
  { value: "confirmed", label: "Confirmed" },
  { value: "partial", label: "Partial" },
  { value: "failed", label: "Failed" },
  { value: "unable_to_confirm", label: "Unable to confirm" },
  { value: "unreviewed", label: "Unreviewed" },
];

function toSelectedSet(collection, legacySingle) {
  const out = new Set();
  const addVal = (raw) => {
    const v = String(raw ?? "").trim();
    if (v) out.add(v);
  };
  if (collection) {
    if (typeof collection.forEach === "function" && typeof collection !== "string") {
      collection.forEach((v) => addVal(v));
    } else if (Array.isArray(collection)) {
      for (const v of collection) addVal(v);
    } else if (typeof collection === "string") {
      addVal(collection);
    }
  }
  if (!out.size && legacySingle !== undefined && legacySingle !== null) {
    addVal(legacySingle);
  }
  return out;
}

function setHasCaseInsensitive(set, value) {
  const needle = String(value ?? "").trim().toLowerCase();
  if (!needle || !set || !set.size) return false;
  for (const item of set) {
    if (String(item).trim().toLowerCase() === needle) return true;
  }
  return false;
}

/**
 * Render the unified Filters popover HTML with multi-select checkbox groups
 * for Phones, Apps (#ov-fp-app), and Outcome (#ov-fp-outcome).
 * Backwards-safe: accepts Sets, Arrays, or legacy single values.
 */
export function renderFiltersPopoverHtml({
  esc = defaultEsc,
  triageItems = [],
  triage = "",
  summary = {},
  devices = [],
  apps = [],
  outcomes = DEFAULT_FILTER_OUTCOMES,
  filters = {},
  selectedDevices,
  selectedApps,
  selectedApp = "",
  app = "",
  selectedOutcomes,
  selectedOutcome = "",
  outcome = "",
  savedFilters = [],
  recentFilters,
  devColorFor = () => "#1C4286",
} = {}) {
  const flt = filters || {};
  const activeTri = String(triage || flt.triage || "").trim();
  const tList = asArray(triageItems).length ? asArray(triageItems) : [
    { k: "total", l: "All", c: Number(summary?.total || 0) },
    { k: "unreviewed", l: "Unreviewed", c: Number(summary?.unreviewed || 0) },
    { k: "confirmed", l: "Confirmed", c: Number(summary?.confirmed || 0) },
    { k: "partial", l: "Partial", c: Number(summary?.partial || 0) },
    { k: "failed", l: "Failed", c: Number(summary?.failed || 0) },
    { k: "manual", l: "Manual", c: Number(summary?.manual || 0) },
  ];

  const devSet = toSelectedSet(
    selectedDevices !== undefined ? selectedDevices : flt.device_ids,
    flt.device_id,
  );
  const appSet = toSelectedSet(
    selectedApps !== undefined ? selectedApps : flt.app_ids,
    selectedApp || app || flt.app_id,
  );
  const outcomeSet = toSelectedSet(
    selectedOutcomes !== undefined ? selectedOutcomes : flt.outcomes,
    selectedOutcome || outcome || flt.outcome,
  );

  const devList = asArray(devices);
  const appList = asArray(apps).map((item) => (
    typeof item === "string" ? { id: item, name: item } : (item || {})
  )).filter((item) => String(item.id || item.name || "").trim() !== "");
  const outcomeList = asArray(outcomes).filter((o) => String(o?.value ?? o?.key ?? "").trim() !== "");

  const allDevsChecked = devSet.size === 0;
  const allAppsChecked = appSet.size === 0;
  const allOutcomesChecked = outcomeSet.size === 0;
  const savedList = asArray(savedFilters)
    .map((sf) => {
      if (typeof sf === "string") {
        const expr = sf.trim();
        return expr ? { id: "", name: expr, where_clause: expr } : null;
      }
      if (!sf || typeof sf !== "object") return null;
      const expr = String(sf.where_clause ?? sf.expr ?? sf.clause ?? "").trim();
      const name = String(sf.name ?? sf.label ?? expr).trim();
      if (!expr && !name) return null;
      return { id: String(sf.id ?? ""), name: name || expr, where_clause: expr };
    })
    .filter(Boolean);
  const rawRecent = recentFilters !== undefined ? asArray(recentFilters) : loadRecentFilters();
  const recentList = [];
  const seenRecent = new Set();
  for (const item of rawRecent) {
    const q = String(item ?? "").trim();
    if (!q || q === "__clock_skew__" || seenRecent.has(q)) continue;
    seenRecent.add(q);
    recentList.push(q);
    if (recentList.length >= MAX_RECENT_FILTERS) break;
  }

  return `
    <div class="ov-multi-pop-head ov-filters-pop-head">
      <strong>Filters</strong>
      <button type="button" class="ov-btn ov-btn-ghost ov-btn-xs" data-ov-fp-act="done" aria-label="Close filters">×</button>
    </div>
    <div class="ov-filters-pop-body">
      <div class="ov-filters-sec">
        <div class="ov-filters-sec-title ov-settings-title">Status</div>
        <div class="ov-filters-chips ov-filters-triage-grid">
          ${tList.map((it) => {
            const active = (it.k === "total" && !activeTri) || activeTri === it.k;
            return `<button type="button" class="ov-filters-triage-pill ov-btn ov-btn-xs${active ? " is-active" : ""}" data-ov-fp-triage="${esc(it.k)}" aria-pressed="${active ? "true" : "false"}">${esc(it.l)} (${Number(it.c || 0)})</button>`;
          }).join("")}
        </div>
      </div>

      <div class="ov-filters-sec" id="ov-fp-phones" role="group" aria-label="Phones">
        <div class="ov-filters-group-head">
          <span class="ov-filters-sec-title ov-settings-title">Phones</span>
          <span class="ov-filters-group-count" id="ov-fp-dev-count">${allDevsChecked ? "All" : `${devSet.size} selected`}</span>
        </div>
        <div class="ov-filters-devlist ov-filters-devices ov-filters-checklist">
          <label class="ov-col-filter-opt ov-filters-opt is-all">
            <input type="checkbox" data-ov-fp-dev-all="1"${allDevsChecked ? " checked" : ""}>
            <span>All phones</span>
          </label>
          ${devList.map((d) => {
            const id = String(d?.id || "");
            const lbl = d?.display_label || d?.alias || d?.label || id;
            const chk = devSet.has(id);
            return `<label class="ov-col-filter-opt ov-filters-opt"><input type="checkbox" data-ov-fp-dev="${esc(id)}"${chk ? " checked" : ""}><span class="ov-dev-dot" style="background:${esc(devColorFor(id))};" aria-hidden="true"></span><span class="ov-filters-opt-label">${esc(lbl)}</span></label>`;
          }).join("") || `<div class="ov-tree-empty">No phones yet.</div>`}
        </div>
      </div>

      <div class="ov-filters-sec" id="ov-fp-app" role="group" aria-label="Apps">
        <div class="ov-filters-group-head">
          <span class="ov-filters-sec-title ov-settings-title">Apps</span>
          <span class="ov-filters-group-count" id="ov-fp-app-count">${allAppsChecked ? "All" : `${appSet.size} selected`}</span>
        </div>
        <div class="ov-filters-checklist">
          <label class="ov-col-filter-opt ov-filters-opt is-all">
            <input type="checkbox" data-ov-fp-app-all="1"${allAppsChecked ? " checked" : ""}>
            <span>All apps</span>
          </label>
          ${appList.map((a) => {
            const val = String(a.id || a.name || "");
            const lbl = String(a.name || a.id || val);
            const chk = setHasCaseInsensitive(appSet, val) || (a.name ? setHasCaseInsensitive(appSet, a.name) : false);
            return `<label class="ov-col-filter-opt ov-filters-opt"><input type="checkbox" data-ov-fp-app-chk="${esc(val)}"${chk ? " checked" : ""}><span class="ov-filters-opt-label">${esc(lbl)}</span></label>`;
          }).join("") || `<div class="ov-tree-empty">No apps yet.</div>`}
        </div>
      </div>

      <div class="ov-filters-sec" id="ov-fp-outcome" role="group" aria-label="Outcome">
        <div class="ov-filters-group-head">
          <span class="ov-filters-sec-title ov-settings-title">Outcome</span>
          <span class="ov-filters-group-count" id="ov-fp-outcome-count">${allOutcomesChecked ? "All" : `${outcomeSet.size} selected`}</span>
        </div>
        <div class="ov-filters-checklist">
          <label class="ov-col-filter-opt ov-filters-opt is-all">
            <input type="checkbox" data-ov-fp-outcome-all="1"${allOutcomesChecked ? " checked" : ""}>
            <span>All outcomes</span>
          </label>
          ${outcomeList.map((o) => {
            const val = String(o.value ?? o.key ?? "");
            const lbl = String(o.label ?? val);
            const chk = setHasCaseInsensitive(outcomeSet, val);
            return `<label class="ov-col-filter-opt ov-filters-opt"><input type="checkbox" data-ov-fp-outcome-chk="${esc(val)}"${chk ? " checked" : ""}><span class="ov-filters-opt-label">${esc(lbl)}</span></label>`;
          }).join("")}
        </div>
      </div>

      ${savedList.length ? `
      <div class="ov-filters-sec" id="ov-fp-saved" role="group" aria-label="Saved filters">
        <div class="ov-filters-group-head">
          <span class="ov-filters-sec-title ov-settings-title">Saved filters</span>
          <span class="ov-filters-group-count">${savedList.length}</span>
        </div>
        <div class="ov-filters-saved-list">
          ${savedList.map((sf) => {
            const shortLabel = sf.name.length > 34 ? `${sf.name.slice(0, 33)}…` : sf.name;
            const tip = sf.where_clause && sf.where_clause !== sf.name ? `${sf.name} — ${sf.where_clause}` : (sf.where_clause || sf.name);
            return `<div class="ov-filters-saved-row"><button type="button" class="ov-filters-triage-pill ov-btn ov-btn-xs ov-filters-saved-btn" data-ov-fp-saved="${esc(sf.where_clause)}" data-ov-fp-saved-id="${esc(sf.id)}" title="${esc(tip)}">${esc(shortLabel)}</button>${sf.id ? `<button type="button" class="ov-filters-saved-del" data-ov-del-filter="${esc(sf.id)}" aria-label="Delete saved filter ${esc(sf.name)}" title="Delete saved filter">×</button>` : ""}</div>`;
          }).join("")}
        </div>
      </div>` : ""}

      ${recentList.length ? `
      <div class="ov-filters-sec" id="ov-fp-recent" role="group" aria-label="Recent filters">
        <div class="ov-filters-group-head">
          <span class="ov-filters-sec-title ov-settings-title">Recent filters</span>
          <span class="ov-filters-group-count">${recentList.length}</span>
        </div>
        <div class="ov-filters-chips ov-filters-triage-grid">
          ${recentList.map((q) => {
            const shortLabel = q.length > 34 ? `${q.slice(0, 33)}…` : q;
            return `<button type="button" class="ov-filters-triage-pill ov-btn ov-btn-xs" data-ov-fp-recent="${esc(q)}" title="${esc(q)}">${esc(shortLabel)}</button>`;
          }).join("")}
        </div>
      </div>` : ""}

      <div class="ov-filters-sec">
        <button type="button" class="ov-btn ov-btn-xs" data-ov-fp-act="where">Advanced filter query (WHERE)…</button>
      </div>
    </div>
    <div class="ov-col-filter-foot ov-filters-pop-foot">
      <button type="button" class="ov-btn ov-btn-ghost ov-btn-xs" data-ov-fp-act="reset">Reset all</button>
      <button type="button" class="ov-btn ov-btn-primary ov-btn-xs" data-ov-fp-act="done">Done</button>
    </div>
  `;
}

/**
 * Mount/update the unified Filters popover contents into `el`.
 */
export function renderFiltersPopover(props = {}) {
  const { el } = props;
  if (!el) return;
  el.innerHTML = renderFiltersPopoverHtml(props);
}

/**
 * Legacy Bar 2 hook — permanently hidden (0px) so only one slim bar occupies chrome.
 */
export function renderBarTwo({ el } = {}) {
  if (!el) return;
  el.hidden = true;
  el.innerHTML = "";
}
