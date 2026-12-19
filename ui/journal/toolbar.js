/**
 * PUMA Canvas × OpenVAL Journal — Single Calm Slim Bar (#ov-bar-1)
 * Chrome budget: 46px (#ov-bar-1); #ov-bar-2 is permanently hidden (0px).
 * Zero wrapping, zero clipping at 1366×768 and 1920×1080.
 * Pure ESM module with zero side effects on import.
 */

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
 *         · Search input (Ctrl+K hint) · Filters ▾ (+ Reset when active)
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

  const effectiveSearch = searchValue !== "" ? searchValue : (flt.search || "");

  const searchFocused = typeof document !== "undefined" && document.activeElement?.id === "ov-flt-search";
  const prevCaretStart = searchFocused ? document.activeElement.selectionStart : null;
  const prevCaretEnd = searchFocused ? document.activeElement.selectionEnd : null;

  const sidebarIconSvg = `<svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="2" y="2.5" width="12" height="11" rx="2"/><path d="M6 2.5v11"/></svg>`;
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
        <span class="ov-kbd ov-search-kbd" aria-hidden="true">Ctrl+K</span>
      </div>

      <button type="button" class="ov-btn${filtersOpen || fltCount > 0 ? " is-active" : ""}" id="ov-filters-btn" data-ov-action="toggle-filters-pop" aria-haspopup="dialog" aria-expanded="${filtersOpen ? "true" : "false"}">Filters${fltCount > 0 ? ` (${fltCount})` : ""} ▾</button>
      ${fltCount > 0 ? `<button type="button" class="ov-btn ov-btn-reset" id="ov-reset-filters-btn" data-ov-action="reset-filters" title="Reset all filters">Reset</button>` : ""}
    </div>

    <div class="ov-bar-1-right">
      <button type="button" class="ov-btn ov-btn-primary" data-ov-action="open-manual">+ Add note</button>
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

/**
 * Legacy Bar 2 hook — permanently hidden (0px) so only one slim bar occupies chrome.
 */
export function renderBarTwo({ el } = {}) {
  if (!el) return;
  el.hidden = true;
  el.innerHTML = "";
}
