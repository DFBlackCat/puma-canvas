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
    return { label: "Ground Truth", tone: "accent" };
  }
  return { label: purpose ? String(purpose) : "Dataset", tone: "slate" };
}

const DEFAULT_TRIAGE_ITEMS = [
  { key: "total", label: "All", tone: "", group: "verdict" },
  { key: "unreviewed", label: "Unreviewed", tone: "slate", group: "verdict" },
  { key: "confirmed", label: "Confirmed", tone: "good", group: "verdict" },
  { key: "partial", label: "Partial", tone: "warn", group: "verdict" },
  { key: "failed", label: "Exec / Failed", tone: "bad", group: "exec", title: "Execution or review failed" },
  { key: "manual", label: "Manual", tone: "violet", group: "origin", title: "Manually recorded observations" },
];

const DEFAULT_FILTER_OUTCOMES = [
  { value: "", label: "Outcome" },
  { value: "passed", label: "Passed" },
  { value: "failed", label: "Failed" },
  { value: "inconclusive", label: "Inconclusive" },
  { value: "manual", label: "Manual" },
  { value: "retracted", label: "Retracted" },
];

/**
 * Render Bar 1 (<= 44px):
 *   Active Session · Run pill + Start/Stop Session + compact clickable triage filter pills
 *   + GTD Info toggle + + Manual + Export + Settings.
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
    const rawLabel = String(item.label ?? "");
    const label = key === "failed" && rawLabel.trim().toLowerCase() === "failed"
      ? "Exec / Failed"
      : rawLabel;
    const titleText = item.title || (key === "failed" ? "Execution or review failed" : (key === "manual" ? "Manually recorded observations" : ""));
    const titleAttr = titleText ? ` title="${esc(titleText)}"` : "";
    return `${sep}
      <button type="button" class="ov-triage-btn" data-ov-triage="${esc(key)}"${tone}${titleAttr} aria-pressed="${isActive ? "true" : "false"}">
        ${dot}<span class="ov-triage-lbl">${esc(label)}</span><span class="ov-triage-count">${count}</span>
      </button>
    `;
  }).join("");

  el.innerHTML = `
    <div class="ov-bar-1-left">
      <div class="ov-assoc-pill${live ? " is-recording" : ""}" title="${esc(live ? `Active session: ${sessionTitle}${runTitle ? ` · Run: ${runTitle}` : ""}` : "No recording session active")}">
        <span class="${live ? "ov-live-dot" : "ov-idle-dot"}" aria-hidden="true"></span>
        <span class="ov-assoc-name">${esc(sessionTitle)}</span>
        ${pMeta ? `<span class="ov-pill is-${esc(pMeta.tone)}">${esc(pMeta.label)}</span>` : ""}
        ${runTitle ? `<span class="ov-assoc-sep" aria-hidden="true">·</span><span class="ov-assoc-run" title="${esc(runTitle)}">${esc(runTitle)}</span>` : ""}
      </div>
      ${live
        ? `<button type="button" class="ov-btn ov-btn-live" data-ov-action="stop-session">Stop</button>`
        : `<button type="button" class="ov-btn" data-ov-action="start-session">Start</button>`}
    </div>

    <div class="ov-bar-1-mid" role="group" aria-label="Triage filters">
      ${triageHtml}
    </div>

    <div class="ov-bar-1-right">
      <button type="button" class="ov-btn${gtdOpen ? " is-active" : ""}" data-ov-action="toggle-gtd" aria-expanded="${gtdOpen ? "true" : "false"}" title="Dataset overview &amp; metadata">Dataset Info</button>
      <button type="button" class="ov-btn ov-btn-primary" data-ov-action="open-manual">+ Manual</button>
      <button type="button" class="ov-btn${exportOpen ? " is-active" : ""}" data-ov-action="toggle-export" aria-pressed="${exportOpen ? "true" : "false"}">Export</button>
      <button type="button" class="ov-btn${settingsOpen ? " is-active" : ""}" data-ov-action="toggle-settings" aria-expanded="${settingsOpen ? "true" : "false"}">Settings</button>
    </div>
  `;
}

/**
 * Render Bar 2 (<= 42px):
 *   Compact selects (#ov-flt-device, #ov-flt-app, #ov-flt-sessrun, #ov-flt-outcome),
 *   #ov-flt-search (with subtle Ctrl+K hint inside), WHERE toggle button,
 *   View switcher (Ledger | Run-Step | App-Grouped),
 *   Density switcher (Compact | Detailed | Technical),
 *   Order toggle (UTC | Causal).
 */
export function renderBarTwo({
  esc = defaultEsc,
  el,
  devices = [],
  apps = [],
  sessions = [],
  runs = [],
  filters = {},
  whereOpen = false,
  whereApplied = false,
  viewMode = "ledger",
  density = "detailed",
  sortMode = "utc",
  filterOutcomes,
  tz = "UTC",
} = {}) {
  if (!el) return;

  const flt = filters || {};
  const devList = asArray(devices);
  const appList = asArray(apps);
  const sessList = asArray(sessions);
  const runList = asArray(runs);
  const outcomeList = asArray(filterOutcomes).length ? filterOutcomes : DEFAULT_FILTER_OUTCOMES;

  const srVal = flt.session_id
    ? `sess:${flt.session_id}`
    : (flt.scenario_run_id ? `run:${flt.scenario_run_id}` : "");

  const isCausal = String(sortMode || "").toLowerCase() === "causal";
  const searchFocused = typeof document !== "undefined" && document.activeElement?.id === "ov-flt-search";
  const prevCaret = searchFocused ? document.activeElement.selectionStart : null;

  el.innerHTML = `
    <div class="ov-bar-2-filters">
      <select class="ov-select ov-flt-sel" id="ov-flt-device" aria-label="Filter by device">
        <option value="">Device: All</option>
        ${devList.map((d) => {
          const val = String(d?.id ?? "");
          const lbl = d?.alias || d?.display_label || d?.label || d?.model || val;
          return `<option value="${esc(val)}"${val === flt.device_id ? " selected" : ""}>${esc(lbl)}</option>`;
        }).join("")}
      </select>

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
        ${runList.length ? `<optgroup label="Scenario Runs">${runList.map((r) => {
          const rid = String(r?.id ?? "");
          const lbl = r?.scenario_name || r?.name || rid;
          return `<option value="run:${esc(rid)}"${srVal === `run:${rid}` ? " selected" : ""}>${esc(lbl)}</option>`;
        }).join("")}</optgroup>` : ""}
      </select>

      <select class="ov-select ov-flt-sel" id="ov-flt-outcome" aria-label="Filter by execution outcome">
        ${outcomeList.map((o) => `
          <option value="${esc(o.value)}"${o.value === flt.outcome ? " selected" : ""}>${esc(o.label)}</option>
        `).join("")}
      </select>
    </div>

    <div class="ov-search-wrap">
      <input class="ov-input" id="ov-flt-search" type="search" value="${esc(flt.search || "")}" placeholder="Search entries…" aria-label="Search journal entries">
      <span class="ov-kbd ov-search-kbd" aria-hidden="true">Ctrl+K</span>
    </div>

    <button type="button" class="ov-btn ov-bar2-btn${whereOpen || whereApplied ? " is-active" : ""}" data-ov-action="toggle-where" aria-expanded="${whereOpen ? "true" : "false"}" title="Toggle WHERE query editor (Ctrl+L)">WHERE</button>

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

      <button type="button" class="ov-btn ov-bar2-btn${isCausal ? " is-active" : ""}" data-ov-action="toggle-sort" aria-pressed="${isCausal ? "true" : "false"}" title="Toggle chronological order (Display TZ: ${esc(tz)})">${isCausal ? "Causal" : "UTC"}</button>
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
