/**
 * PUMA Canvas × OpenVAL Journal — Slim 2-Bar Chrome (Bar 1 & Bar 2)
 * Target chrome budget: <= 44px (#ov-bar-1) + <= 42px (#ov-bar-2) = <= 86-88px total.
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

function defaultPurposeMeta(purpose) {
  const key = String(purpose || "").toLowerCase();
  if (key.includes("valid") || key.includes("gold") || key.includes("ref")) {
    return { label: "Validation", tone: "good" };
  }
  if (key.includes("train") || key.includes("dev") || key.includes("smoke")) {
    return { label: "Sandbox", tone: "warn" };
  }
  if (key.includes("case") || key.includes("forens") || key.includes("ground")) {
    return { label: "Ground truth", tone: "accent" };
  }
  return { label: purpose ? String(purpose) : "Dataset", tone: "slate" };
}

const DEFAULT_TRIAGE_ITEMS = [
  { key: "total", label: "All", tone: "", group: "verdict" },
  { key: "unreviewed", label: "Unreviewed", tone: "slate", group: "verdict" },
  { key: "confirmed", label: "Confirmed", tone: "good", group: "verdict" },
  { key: "partial", label: "Partial", tone: "warn", group: "verdict" },
  { key: "failed", label: "Failed", tone: "bad", group: "exec", title: "Failed execution or review verdict" },
  { key: "manual", label: "Manual", tone: "violet", group: "origin", title: "Manually recorded observations" },
];

const DEFAULT_FILTER_OUTCOMES = [
  { value: "", label: "Outcome" },
  { value: "passed", label: "Passed" },
  { value: "failed", label: "Failed" },
  { value: "inconclusive", label: "Inconclusive" },
  { value: "manual", label: "Manual" },
  { value: "retracted", label: "Removed" },
];

/**
 * Render Bar 1 (<= 44px):
 *   Active Session · Run pill + Start/Stop + compact clickable triage filter pills
 *   + optional Split view Close + Overview toggle + + Manual + Export + View options.
 */
export function renderBarOne({
  esc = defaultEsc,
  el,
  activeSession = null,
  activeRun = null,
  summary = {},
  triage = "",
  exportOpen = false,
  settingsOpen = false,
  gtdOpen = false,
  splitViewOpen = false,
  purposeMeta = defaultPurposeMeta,
  triageItems,
} = {}) {
  if (!el) return;

  const s = summary || {};
  const live = activeSession || null;
  const pMeta = live ? (purposeMeta(live.dataset_purpose) || defaultPurposeMeta(live.dataset_purpose)) : null;
  const items = asArray(triageItems).length ? triageItems : DEFAULT_TRIAGE_ITEMS;

  const sessionTitle = live ? (live.name || live.id || "Live session") : "No active session";
  const runTitle = activeRun ? (activeRun.scenario_name || activeRun.name || activeRun.id || "") : "";

  const triageGroupOf = (item) => {
    if (item?.group) return item.group;
    const k = String(item?.key || "");
    if (k === "failed") return "exec";
    if (k === "manual") return "origin";
    return "verdict";
  };

  let prevGroup = "";
  const triageHtml = items.map((item) => {
    const key = String(item.key || "");
    const rawCount = s[key] ?? (key === "total" ? (s.all ?? s.entries ?? 0) : 0);
    const count = Number(rawCount || 0);
    const isActive = (key === "total" && !triage) || triage === key;
    const tone = item.tone ? ` data-tone="${esc(item.tone)}"` : "";
    const dot = item.tone ? `<span class="ov-triage-dot" aria-hidden="true"></span>` : "";
    const grp = triageGroupOf(item);
    const needSep = Boolean(prevGroup) && (item.groupStart === true || key === "failed" || key === "manual" || grp !== prevGroup);
    const sep = needSep ? `<span class="ov-triage-sep" aria-hidden="true">|</span>` : "";
    prevGroup = grp;
    const label = String(item.label ?? "");
    const titleText = item.title || (key === "failed" ? "Failed execution or review verdict" : (key === "manual" ? "Manually recorded observations" : ""));
    const titleAttr = titleText ? ` title="${esc(titleText)}"` : "";
    return `${sep}
      <button type="button" class="ov-triage-btn" data-ov-triage="${esc(key)}"${tone}${titleAttr} aria-pressed="${isActive ? "true" : "false"}">
        ${dot}<span class="ov-triage-lbl">${esc(label)}</span><span class="ov-triage-count">${count}</span>
      </button>
    `;
  }).join("");

  const assocTooltip = live
    ? `Active session: ${sessionTitle}${runTitle ? ` · Run: ${runTitle}` : ""}`
    : (runTitle ? `Filtered run: ${runTitle}` : "No recording session active");
  const assocMainHtml = !live && runTitle
    ? `<span class="ov-assoc-name ov-assoc-run-only" title="${esc(runTitle)}">Run: ${esc(runTitle)}</span>`
    : `<span class="ov-assoc-name">${esc(sessionTitle)}</span>${pMeta ? `<span class="ov-pill is-${esc(pMeta.tone)}">${esc(pMeta.label)}</span>` : ""}${runTitle ? `<span class="ov-assoc-sep" aria-hidden="true">·</span><span class="ov-assoc-run" title="${esc(runTitle)}">${esc(runTitle)}</span>` : ""}`;
  const viewIconSvg = `<svg width="12" height="12" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" aria-hidden="true"><path d="M2 4h8M13 4h1M2 8h2M7 8h7M2 12h6M11 12h3"/><circle cx="11.5" cy="4" r="1.5"/><circle cx="5.5" cy="8" r="1.5"/><circle cx="9.5" cy="12" r="1.5"/></svg>`;

  el.innerHTML = `
    <div class="ov-bar-1-left">
      <div class="ov-assoc-pill${live ? " is-recording" : ""}" title="${esc(assocTooltip)}">
        <span class="${live ? "ov-live-dot" : "ov-idle-dot"}" aria-hidden="true"></span>
        ${assocMainHtml}
      </div>
      ${live
        ? `<button type="button" class="ov-btn ov-btn-live" data-ov-action="stop-session">Stop</button>`
        : `<button type="button" class="ov-btn" data-ov-action="start-session">Start</button>`}
      ${splitViewOpen ? `<button type="button" class="ov-btn ov-btn-split-close" data-ov-action="close-split-view" title="Close split evidence viewer">Split view · Close ×</button>` : ""}
    </div>

    <div class="ov-bar-1-mid" role="group" aria-label="Triage filters">
      ${triageHtml}
    </div>

    <div class="ov-bar-1-right">
      <button type="button" class="ov-btn${gtdOpen ? " is-active" : ""}" data-ov-action="toggle-gtd" aria-expanded="${gtdOpen ? "true" : "false"}" title="Dataset overview and phone details">Overview</button>
      <button type="button" class="ov-btn ov-btn-primary" data-ov-action="open-manual">+ Manual</button>
      <button type="button" class="ov-btn${exportOpen ? " is-active" : ""}" data-ov-action="toggle-export" aria-pressed="${exportOpen ? "true" : "false"}">Export</button>
      <button type="button" class="ov-btn${settingsOpen ? " is-active" : ""}" data-ov-action="toggle-settings" aria-expanded="${settingsOpen ? "true" : "false"}" title="View options: theme, density, columns">${viewIconSvg}<span>View</span></button>
    </div>
  `;
}

/**
 * Render Bar 2 (<= 42px):
 *   Multi-select Phones trigger (#ov-flt-device-btn), compact selects
 *   (#ov-flt-app, #ov-flt-sessrun, #ov-flt-outcome), #ov-flt-search
 *   (with subtle Ctrl+K hint inside), Filter query toggle button,
 *   contextual Reset filters button, View switcher (Ledger | Run-Step | App-Grouped),
 *   Density switcher (Compact | Detailed | Technical), Order toggle (Time order | Linked order).
 */
export function renderBarTwo({
  esc = defaultEsc,
  el,
  devices = [],
  apps = [],
  sessions = [],
  runs = [],
  filters = {},
  selectedDeviceIds,
  activeFilterCount = 0,
  whereOpen = false,
  whereApplied = false,
  viewMode = "ledger",
  density = "detailed",
  sortMode = "utc",
  filterOutcomes,
  tz = "Europe/London",
} = {}) {
  if (!el) return;

  const flt = filters || {};
  const devList = asArray(devices);
  const appList = asArray(apps);
  const sessList = asArray(sessions);
  const runList = asArray(runs);
  const outcomeList = asArray(filterOutcomes).length ? filterOutcomes : DEFAULT_FILTER_OUTCOMES;

  const selDevSet = new Set();
  if (selectedDeviceIds instanceof Set || Array.isArray(selectedDeviceIds)) {
    for (const id of selectedDeviceIds) {
      if (id !== undefined && id !== null && String(id) !== "") {
        selDevSet.add(String(id));
      }
    }
  } else if (flt.device_id) {
    selDevSet.add(String(flt.device_id));
  }
  const selDevCount = selDevSet.size;
  const devLabelOf = (d) => String(d?.alias || d?.display_label || d?.label || d?.model || d?.id || "");
  const selDevNames = Array.from(selDevSet).map((id) => {
    const match = devList.find((d) => String(d?.id ?? "") === id);
    return match ? devLabelOf(match) : id;
  });
  const phoneBtnLabel = selDevCount === 0
    ? "Phones: All"
    : (selDevCount === 1 ? `Phones: ${selDevNames[0]}` : `Phones: ${selDevCount} selected`);
  const phoneBtnTitle = selDevCount === 0
    ? "Filter by phones (all shown)"
    : `Selected phones: ${selDevNames.join(", ")}`;

  const fltCount = Math.max(0, Number(activeFilterCount || 0));

  const srVal = flt.session_id
    ? `sess:${flt.session_id}`
    : (flt.scenario_run_id ? `run:${flt.scenario_run_id}` : "");

  const isCausal = String(sortMode || "").toLowerCase() === "causal";
  const searchFocused = typeof document !== "undefined" && document.activeElement?.id === "ov-flt-search";
  const prevCaret = searchFocused ? document.activeElement.selectionStart : null;

  el.innerHTML = `
    <div class="ov-bar-2-filters">
      <button type="button" class="ov-select ov-flt-sel ov-multi-btn${selDevCount > 0 ? " is-active" : ""}" id="ov-flt-device-btn" data-ov-action="toggle-device-filter" aria-haspopup="dialog" aria-expanded="false" aria-label="Filter by phones" title="${esc(phoneBtnTitle)}">${esc(phoneBtnLabel)}</button>

      <select class="ov-select ov-flt-sel" id="ov-flt-app" aria-label="Filter by app">
        <option value="">App: All</option>
        ${appList.map((a) => {
          const val = String(a?.id ?? "");
          const lbl = a?.name || a?.label || val;
          return `<option value="${esc(val)}"${val === flt.app_id ? " selected" : ""}>${esc(lbl)}</option>`;
        }).join("")}
      </select>

      <select class="ov-select ov-flt-sel ov-flt-sel-wide" id="ov-flt-sessrun" aria-label="Filter by session or run">
        <option value="">Session / Run</option>
        ${sessList.length ? `<optgroup label="Sessions">${sessList.map((s) => {
          const sid = String(s?.id ?? "");
          const lbl = s?.name || sid;
          return `<option value="sess:${esc(sid)}"${srVal === `sess:${sid}` ? " selected" : ""}>${esc(lbl)}${s?.status === "recording" ? " ●" : ""}</option>`;
        }).join("")}</optgroup>` : ""}
        ${runList.length ? `<optgroup label="Scenario runs">${runList.map((r) => {
          const rid = String(r?.id ?? "");
          const lbl = r?.scenario_name || r?.name || rid;
          return `<option value="run:${esc(rid)}"${srVal === `run:${rid}` ? " selected" : ""}>${esc(lbl)}</option>`;
        }).join("")}</optgroup>` : ""}
      </select>

      <select class="ov-select ov-flt-sel" id="ov-flt-outcome" aria-label="Filter by outcome">
        ${outcomeList.map((o) => `
          <option value="${esc(o.value)}"${o.value === flt.outcome ? " selected" : ""}>${esc(o.label)}</option>
        `).join("")}
      </select>
    </div>

    <div class="ov-search-wrap">
      <input class="ov-input" id="ov-flt-search" type="search" value="${esc(flt.search || "")}" placeholder="Search entries…" aria-label="Search journal entries">
      <span class="ov-kbd ov-search-kbd" aria-hidden="true">Ctrl+K</span>
    </div>

    <button type="button" class="ov-btn ov-bar2-btn${whereOpen || whereApplied ? " is-active" : ""}" data-ov-action="toggle-where" aria-expanded="${whereOpen ? "true" : "false"}" title="Open filter query box (Ctrl+L)">Filter query</button>
    ${fltCount > 0 ? `<button type="button" class="ov-btn ov-btn-reset" id="ov-reset-filters-btn" data-ov-action="reset-filters" title="Clear all filters and query">${fltCount > 1 ? `Reset filters (${fltCount})` : "Reset filters"}</button>` : ""}

    <div class="ov-bar-2-modes">
      <div class="ov-seg" role="group" aria-label="View mode">
        <button type="button" class="ov-seg-btn" data-ov-view="ledger" aria-pressed="${viewMode === "ledger" ? "true" : "false"}">Ledger</button>
        <button type="button" class="ov-seg-btn" data-ov-view="runs" aria-pressed="${viewMode === "runs" ? "true" : "false"}">Run-Step</button>
        <button type="button" class="ov-seg-btn" data-ov-view="apps" aria-pressed="${viewMode === "apps" ? "true" : "false"}">App-Grouped</button>
      </div>

      <div class="ov-seg" role="group" aria-label="Row density">
        <button type="button" class="ov-seg-btn" data-ov-density="compact" aria-pressed="${density === "compact" ? "true" : "false"}">Compact</button>
        <button type="button" class="ov-seg-btn" data-ov-density="detailed" aria-pressed="${density === "detailed" ? "true" : "false"}">Detailed</button>
        <button type="button" class="ov-seg-btn" data-ov-density="technical" aria-pressed="${density === "technical" ? "true" : "false"}">Technical</button>
      </div>

      <button type="button" class="ov-btn ov-bar2-btn${isCausal ? " is-active" : ""}" data-ov-action="toggle-sort" aria-pressed="${isCausal ? "true" : "false"}" title="Switch between time order and linked order (Time zone: ${esc(tz)})">${isCausal ? "Linked order" : "Time order"}</button>
    </div>
  `;

  if (searchFocused) {
    const sEl = el.querySelector("#ov-flt-search");
    if (sEl) {
      sEl.focus();
      const pos = typeof prevCaret === "number" ? prevCaret : sEl.value.length;
      try {
        sEl.setSelectionRange(pos, pos);
      } catch {
        // Ignore if input type rejects selection range
      }
    }
  }
}
