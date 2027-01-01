/**
 * PUMA Canvas × OpenVAL Journal — Shell Skeleton, GTD Overview, Settings & Status Bar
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

function defaultAppIcon() {
  return `<svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.4"><rect x="2" y="2" width="12" height="12" rx="3"/><path d="M5 6h6M5 9.5h4"/></svg>`;
}

function formatShortTs(iso, tz) {
  if (!iso) return "";
  try {
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return String(iso);
    const opts = {
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
      hour12: false,
    };
    if (tz && tz !== "UTC" && tz !== "local") {
      opts.timeZone = tz;
    } else if (tz === "UTC") {
      opts.timeZone = "UTC";
    }
    return new Intl.DateTimeFormat("en-GB", opts).format(d);
  } catch {
    return String(iso).slice(0, 19).replace("T", " ");
  }
}

function buildDeviceAliasCounts(devices) {
  const counts = new Map();
  for (const d of devices) {
    const alias = String(d?.alias || d?.display_label || d?.label || d?.model || d?.id || "").trim().toLowerCase();
    counts.set(alias, (counts.get(alias) || 0) + 1);
  }
  return counts;
}

function formatDeviceTitle(d, aliasCounts) {
  const alias = String(d?.alias || d?.display_label || d?.label || d?.model || d?.id || "Device").trim();
  const isDup = (aliasCounts.get(alias.toLowerCase()) || 0) > 1;
  if (isDup && d?.id) {
    const tail = String(d.id).slice(-4);
    return `${alias} (${tail})`;
  }
  return alias;
}

function isHiddenColumn(hiddenColumns, colId) {
  if (!hiddenColumns) return false;
  if (hiddenColumns instanceof Set) return hiddenColumns.has(colId);
  if (Array.isArray(hiddenColumns)) return hiddenColumns.includes(colId);
  return false;
}

export const RECENT_FILTERS_STORAGE_KEY = "puma_journal_recent_filters";
export const MAX_RECENT_FILTERS = 5;

const shellEnhancedMounts = new WeakSet();
let recentFilterDocBound = false;

function getSafeStorage(storage) {
  if (storage && typeof storage.getItem === "function" && typeof storage.setItem === "function") {
    return storage;
  }
  try {
    const s = globalThis.localStorage;
    if (s && typeof s.getItem === "function" && typeof s.setItem === "function") {
      return s;
    }
  } catch {
    return null;
  }
  return null;
}

/**
 * Load up to 5 most recent valid filter expressions from localStorage.
 */
export function loadRecentFilters(storage) {
  const s = getSafeStorage(storage);
  if (!s) return [];
  try {
    const raw = s.getItem(RECENT_FILTERS_STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    const seen = new Set();
    const out = [];
    for (const item of parsed) {
      const q = String(item ?? "").trim();
      if (!q || q === "__clock_skew__" || seen.has(q)) continue;
      seen.add(q);
      out.push(q);
      if (out.length >= MAX_RECENT_FILTERS) break;
    }
    return out;
  } catch {
    return [];
  }
}

/**
 * Save a valid filter expression to the MRU list (capped at 5 entries).
 */
export function recordRecentFilter(query, storage) {
  const clean = String(query ?? "").trim();
  const current = loadRecentFilters(storage);
  if (!clean || clean === "__clock_skew__") return current;
  const next = [clean, ...current.filter((item) => item !== clean)].slice(0, MAX_RECENT_FILTERS);
  const s = getSafeStorage(storage);
  if (s) {
    try {
      s.setItem(RECENT_FILTERS_STORAGE_KEY, JSON.stringify(next));
    } catch {
      // Ignore storage quota or privacy-mode errors.
    }
  }
  return next;
}

export function getLastValidFilter(storage) {
  const list = loadRecentFilters(storage);
  return list.length ? list[0] : "";
}

/**
 * Render the `.ov-where-error` banner with an inline `Restore last valid filter` action.
 * Returns an empty string at rest (when no parse error is present).
 */
export function renderWhereErrorHtml({
  esc = defaultEsc,
  error = null,
  lastValidFilter = "",
} = {}) {
  if (!error) return "";
  const msg = typeof error === "string" ? error : String(error.message || "Filter could not be parsed.");
  const pos = (typeof error === "object" && error !== null && error.position !== undefined && error.position !== null)
    ? ` (pos ${esc(error.position)})`
    : "";
  const hint = (typeof error === "object" && error !== null && error.hint)
    ? ` — ${esc(error.hint)}`
    : "";
  const last = String(lastValidFilter || "").trim();
  const restoreBtn = last
    ? `<button type="button" class="ov-btn ov-btn-xs" data-ov-action="where-restore-last" data-ov-last-filter="${esc(last)}" title="Restore last valid filter: ${esc(last)}" style="margin-left:8px;">Restore last valid filter</button>`
    : "";
  return `<div class="ov-where-error" role="alert"><span class="ov-where-error-text">${esc(msg)}${pos}${hint}</span>${restoreBtn}</div>`;
}

/**
 * Render the sleek single-line OpenVAL-style collapsible WHERE bar inside #ov-where-drawer.
 */
export function renderWhereBar({
  esc = defaultEsc,
  el,
  whereText = "",
  whereApplied = "",
  whereOpen = false,
  whereError = null,
  orderByLabel = "",
  sortMode = "physical",
  lastValidFilter = "",
  queryMs,
} = {}) {
  if (!el) return "";
  const effectiveOrder = String(orderByLabel || "").trim()
    || (String(sortMode || "").toLowerCase() === "causal" ? "Linked order" : "Time (newest)");
  const errHtml = renderWhereErrorHtml({
    esc,
    error: whereError,
    lastValidFilter: lastValidFilter || getLastValidFilter(),
  });
  const hasApplied = Boolean(String(whereApplied || "").trim());
  const timingHtml = queryMs !== undefined && queryMs !== null && Number.isFinite(Number(queryMs))
    ? `<span class="ov-where-timing" title="Last query duration">${esc(queryMs)} ms</span>`
    : "";
  const cleanOrder = String(effectiveOrder || "").replace(/^\s*ORDER\s+BY\s+/i, "");
  const html = `
    <div class="ov-where-bar${hasApplied ? " is-applied" : ""}">
      <span class="ov-where-prefix" aria-hidden="true">WHERE</span>
      <input type="text" class="ov-input ov-where-input" id="ov-where-input" value="${esc(whereText)}" placeholder="e.g. app = 'Google Chrome' AND outcome = 'confirmed'" spellcheck="false" autocomplete="off" aria-label="WHERE filter query">
      <div class="ov-where-bar-actions">
        <button type="button" class="ov-btn ov-btn-primary ov-btn-xs" data-ov-action="where-apply">Apply</button>
        <button type="button" class="ov-btn ov-btn-xs" data-ov-action="where-save">Save…</button>
        <button type="button" class="ov-btn ov-btn-ghost ov-btn-xs" data-ov-action="where-clear">Clear</button>
      </div>
      ${timingHtml}
      <span class="ov-order-by-pill" id="ov-order-by-pill" title="Current row ordering">ORDER BY ${esc(cleanOrder)}</span>
    </div>
    ${errHtml}
  `;
  if (el) {
    el.hidden = !whereOpen;
    el.innerHTML = html;
  }
  return html;
}

function bindShellFilterEnhancements(mount) {
  if (!mount || typeof mount.addEventListener !== "function" || shellEnhancedMounts.has(mount)) return;
  shellEnhancedMounts.add(mount);

  let lastValid = getLastValidFilter();
  let prevValid = lastValid;
  let lastCommitted = "";
  let prevRecentSnapshot = null;
  let pendingCandidate = "";
  let pendingTimer = null;

  const clearPending = () => {
    if (pendingTimer !== null && typeof clearTimeout === "function") {
      clearTimeout(pendingTimer);
    }
    pendingTimer = null;
    pendingCandidate = "";
  };

  const rollbackServerRejected = () => {
    if (!lastCommitted) return;
    const input = typeof mount.querySelector === "function" ? mount.querySelector("#ov-where-input") : null;
    const currentInput = String(input?.value || "").trim();
    if (currentInput && currentInput !== lastCommitted) return;
    lastValid = prevValid;
    if (Array.isArray(prevRecentSnapshot)) {
      const s = getSafeStorage();
      if (s) {
        try {
          s.setItem(RECENT_FILTERS_STORAGE_KEY, JSON.stringify(prevRecentSnapshot));
        } catch {
          // Ignore storage quota or privacy-mode errors.
        }
      }
    }
    lastCommitted = "";
    prevRecentSnapshot = null;
  };

  const injectRestoreButton = () => {
    if (typeof mount.querySelector !== "function" || typeof document === "undefined") return;
    const errEl = mount.querySelector("#ov-where-drawer .ov-where-error");
    if (!errEl) return;
    if (pendingCandidate) {
      clearPending();
    } else {
      rollbackServerRejected();
    }
    if (!lastValid || errEl.querySelector('[data-ov-action="where-restore-last"]')) return;
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "ov-btn ov-btn-xs";
    btn.setAttribute("data-ov-action", "where-restore-last");
    btn.setAttribute("data-ov-last-filter", lastValid);
    btn.title = `Restore last valid filter: ${lastValid}`;
    btn.style.marginLeft = "8px";
    btn.textContent = "Restore last valid filter";
    errEl.appendChild(btn);
  };

  const scheduleCommitIfValid = (rawExpr) => {
    const clean = String(rawExpr || "").trim();
    if (!clean || clean === "__clock_skew__") return;
    clearPending();
    pendingCandidate = clean;
    if (typeof setTimeout === "function") {
      pendingTimer = setTimeout(() => {
        const candidate = pendingCandidate;
        pendingTimer = null;
        pendingCandidate = "";
        const errEl = typeof mount.querySelector === "function"
          ? mount.querySelector("#ov-where-drawer .ov-where-error")
          : null;
        if (!errEl && candidate) {
          prevValid = lastValid;
          prevRecentSnapshot = loadRecentFilters();
          lastValid = candidate;
          lastCommitted = candidate;
          recordRecentFilter(candidate);
        }
      }, 0);
    }
  };

  mount.addEventListener("click", (ev) => {
    const target = ev.target;
    if (!target || typeof target.closest !== "function") return;
    const restoreBtn = target.closest('[data-ov-action="where-restore-last"]');
    if (restoreBtn) {
      const expr = String(restoreBtn.getAttribute("data-ov-last-filter") || lastValid || "").trim();
      if (!expr) return;
      const input = typeof mount.querySelector === "function" ? mount.querySelector("#ov-where-input") : null;
      const applyBtn = typeof mount.querySelector === "function" ? mount.querySelector('[data-ov-action="where-apply"]') : null;
      if (input) input.value = expr;
      if (applyBtn && typeof applyBtn.click === "function") {
        applyBtn.click();
      }
      return;
    }
    if (target.closest('[data-ov-action="where-apply"]')) {
      const input = typeof mount.querySelector === "function" ? mount.querySelector("#ov-where-input") : null;
      if (input) scheduleCommitIfValid(input.value);
      return;
    }
    const presetBtn = target.closest("#ov-where-drawer [data-ov-preset]");
    if (presetBtn) {
      scheduleCommitIfValid(presetBtn.dataset?.ovPreset || "");
    }
  });

  mount.addEventListener("keydown", (ev) => {
    if (ev.target?.id === "ov-where-input" && ev.key === "Enter" && !ev.shiftKey) {
      scheduleCommitIfValid(ev.target.value || "");
    }
  });

  const whereDrawer = typeof mount.querySelector === "function" ? mount.querySelector("#ov-where-drawer") : null;
  if (whereDrawer && typeof MutationObserver === "function") {
    const observer = new MutationObserver(() => {
      injectRestoreButton();
    });
    observer.observe(whereDrawer, { childList: true, subtree: true });
    injectRestoreButton();
  }

  if (!recentFilterDocBound && typeof document !== "undefined" && typeof document.addEventListener === "function") {
    recentFilterDocBound = true;
    document.addEventListener("click", (ev) => {
      if (ev.defaultPrevented) return;
      const target = ev.target;
      if (!target || typeof target.closest !== "function") return;
      if (target.closest("[data-ov-del-filter]")) return;
      const savedBtn = target.closest("[data-ov-fp-saved]");
      const recentBtn = target.closest("[data-ov-fp-recent]");
      const chipBtn = savedBtn || recentBtn;
      if (!chipBtn) return;
      const expr = String(
        savedBtn
          ? (savedBtn.getAttribute("data-ov-fp-saved") || "")
          : (recentBtn.getAttribute("data-ov-fp-recent") || ""),
      ).trim();
      if (!expr) return;
      const pop = chipBtn.closest(".ov-filters-pop");
      const root = document.querySelector("#journal-workspace");
      if (!root) return;
      const drawer = root.querySelector("#ov-where-drawer");
      if (pop) {
        if (drawer && drawer.hidden) {
          pop.querySelector('[data-ov-fp-act="where"]')?.click?.();
        } else {
          pop.querySelector('[data-ov-fp-act="done"]')?.click?.();
        }
      }
      const input = root.querySelector("#ov-where-input");
      const applyBtn = root.querySelector('[data-ov-action="where-apply"]');
      if (input) input.value = expr;
      if (applyBtn && typeof applyBtn.click === "function") {
        applyBtn.click();
      }
    });
  }
}

/**
 * Mount the single-bar OpenVAL journal skeleton into the workspace container.
 * #ov-bar-2 and inline #ov-gtd-overview remain hidden so maximum vertical space goes to the grid.
 */
export function renderShellSkeleton(mount) {
  if (!mount) return null;
  mount.classList.add("ov-journal-root");
  mount.innerHTML = `
    <div class="ov-bar-1" id="ov-bar-1" role="region" aria-label="Journal toolbar"></div>
    <div class="ov-bar-2" id="ov-bar-2" hidden role="region" aria-label="Journal filters and views"></div>
    <div class="ov-quick-record" id="ov-quick-record" hidden role="region" aria-label="Quick manual activity recorder"></div>
    <div class="ov-gtd-overview" id="ov-gtd-overview" hidden aria-hidden="true" role="region" aria-label="Dataset overview"></div>
    <div class="ov-where-drawer" id="ov-where-drawer" hidden role="region" aria-label="Filter query editor">
      <div class="ov-where-bar">
        <span class="ov-where-prefix" aria-hidden="true">WHERE</span>
        <input type="text" class="ov-input ov-where-input" id="ov-where-input" value="" placeholder="e.g. app = 'Google Chrome' AND outcome = 'confirmed'" spellcheck="false" autocomplete="off" aria-label="WHERE filter query">
        <div class="ov-where-bar-actions">
          <button type="button" class="ov-btn ov-btn-primary ov-btn-xs" data-ov-action="where-apply">Apply</button>
          <button type="button" class="ov-btn ov-btn-xs" data-ov-action="where-save">Save…</button>
          <button type="button" class="ov-btn ov-btn-ghost ov-btn-xs" data-ov-action="where-clear">Clear</button>
        </div>
        <span class="ov-order-by-pill" id="ov-order-by-pill" title="Current row ordering">ORDER BY Time (newest)</span>
      </div>
    </div>
    <div class="ov-pending-intervention-banner" id="ov-pending-intervention-banner" hidden role="alert" aria-live="polite"></div>
    <div class="ov-clock-banner" id="ov-clock-banner" hidden role="status"></div>
    <div class="ov-shell" id="ov-shell">
      <aside class="ov-tree-pane" id="ov-tree-pane" aria-label="Runs and sessions"></aside>
      <section class="ov-grid-pane" id="ov-grid-pane" aria-label="Activity journal">
        <div class="ov-timeline-shell" id="ov-timeline-shell" hidden role="region" aria-label="Synchronized multi-track run timeline"></div>
        <div class="ov-journal-section-bar" id="ov-journal-section-bar" hidden role="region" aria-label="Journal list controls"></div>
        <div class="ov-grid-scroll" id="ov-grid-scroll"></div>
        <div class="ov-env-pane" id="ov-env-pane" hidden role="region" aria-label="Environment observations and version checkpoints" style="flex:1 1 auto;min-height:0;overflow:auto;"></div>
        <div class="ov-batch-bar" id="ov-batch-bar" hidden role="region" aria-label="Batch actions"></div>
        <nav class="ov-pagination-bar" id="ov-pagination-bar" hidden aria-label="Journal pagination"></nav>
        <footer class="ov-status-bar" id="ov-status-bar"></footer>
      </section>
      <div class="ov-insp-resizer" id="ov-insp-resizer" role="separator" aria-orientation="vertical" aria-label="Resize entry inspector" aria-valuemin="320" aria-valuemax="640" aria-valuenow="380" aria-valuetext="380 pixels" title="Drag or use Left and Right arrow keys to resize inspector. Double-click to reset." tabindex="0" hidden></div>
      <aside class="ov-inspector-pane" id="ov-inspector-pane" aria-label="Entry inspector"></aside>
    </div>
    <div class="ov-export-hub" id="ov-export-hub" hidden role="region" aria-label="Export hub"></div>
    <div id="ov-modal-root" class="ov-modal-root" aria-live="polite"></div>
    <div id="ov-ctx-menu" class="ov-ctx-menu" role="menu" hidden></div>
    <div id="ov-live-announcer" class="ov-sr-only" role="status" aria-live="polite" aria-atomic="true"></div>
  `;
  bindShellFilterEnhancements(mount);
  return mount;
}

/**
 * Render the collapsible Ground-Truth Dataset (GTD) Overview panel.
 * Displays 4 crisp horizontal sub-cards:
 *   1. Participating Devices (editable alias + inline edit button)
 *   2. OS & Platform (platform, version/build, active epochs)
 *   3. Application Inventory (SVG icon, name, package, observed versions, activity count)
 *   4. Acquisition & Session Metadata (session, purpose badge, TZ, environment, time range, counts)
 */
export function renderGtdOverview({
  esc = defaultEsc,
  el,
  devices = [],
  apps = [],
  activeSession = null,
  runs = [],
  entries = [],
  timezone = "UTC",
  expanded = false,
  purposeMeta = defaultPurposeMeta,
  safeAppIcon = defaultAppIcon,
} = {}) {
  if (!el) return;
  el.hidden = !expanded;
  if (!expanded) return;

  const devList = asArray(devices);
  const appList = asArray(apps);
  const runList = asArray(runs);
  const entryList = asArray(entries);
  const aliasCounts = buildDeviceAliasCounts(devList);

  // Derive OS / Platform entries
  const osRows = [];
  const seenOs = new Set();
  for (const d of devList) {
    const platform = d?.platform || d?.os || d?.os_name || "Android";
    const osVersion = d?.os_version || d?.android_version || d?.version || "";
    const build = d?.os_build || d?.build_id || d?.build || "";
    const sig = `${platform}|${osVersion}|${build}`;
    if (!seenOs.has(sig)) {
      seenOs.add(sig);
      osRows.push({
        platform,
        osVersion,
        build,
        deviceCount: devList.filter((x) => {
          const xp = x?.platform || x?.os || x?.os_name || "Android";
          const xv = x?.os_version || x?.android_version || x?.version || "";
          const xb = x?.os_build || x?.build_id || x?.build || "";
          return `${xp}|${xv}|${xb}` === sig;
        }).length,
      });
    }
  }
  const epochIds = new Set();
  for (const e of entryList) {
    if (e?.clock_epoch_id || e?.epoch_id || e?.epoch) {
      epochIds.add(e.clock_epoch_id || e.epoch_id || e.epoch);
    }
  }
  for (const r of runList) {
    if (r?.epoch_id) epochIds.add(r.epoch_id);
  }
  const activeEpochs = epochIds.size || (devList.length ? devList.length : 0);

  // Derive Application activity counts & observed versions from entries
  const appStats = new Map();
  for (const e of entryList) {
    const appId = String(e?.app_id || e?.package_name || e?.app_name || "").trim();
    if (!appId) continue;
    let stat = appStats.get(appId);
    if (!stat) {
      stat = { count: 0, versions: new Set(), name: e?.app_name || appId, pkg: e?.package_name || e?.app_id || "" };
      appStats.set(appId, stat);
    }
    stat.count += 1;
    if (e?.app_version) stat.versions.add(String(e.app_version));
  }

  // Dedupe mergedApps by normalised lowercase name so e.g. "Google Chrome"
  // (versioned + unversioned records) collapses into one crisp row.
  const mergedByName = new Map();
  const seenAppKeys = new Set();
  const matchedStatKeys = new Set();
  const normVer = (v) => String(v || "").trim().replace(/^v/i, "");
  const upsertApp = ({ id, name, pkg, versions = [], pinned = "", count = 0 }) => {
    const cleanName = String(name || pkg || id || "Unknown App").trim();
    const normKey = cleanName.toLowerCase();
    let rec = mergedByName.get(normKey);
    if (!rec) {
      rec = { id: id || cleanName, name: cleanName, pkg: "", versions: new Set(), pinned: "", count: 0 };
      mergedByName.set(normKey, rec);
    }
    if (!rec.pkg && pkg) rec.pkg = String(pkg);
    if (!rec.pinned && pinned) rec.pinned = normVer(pinned);
    for (const v of versions) {
      const nv = normVer(v);
      if (nv) rec.versions.add(nv);
    }
    rec.count += Number(count || 0);
  };

  for (const a of appList) {
    const key = String(a?.id || a?.package_name || a?.pkg || a?.name || "").trim();
    if (!key) continue;
    const rawName = String(a?.name || a?.label || key).trim();
    const rawPkg = String(a?.package_name || a?.pkg || (key.includes(".") ? key : "")).trim();
    const versions = [];
    if (a?.version) versions.push(a.version);
    for (const v of asArray(a?.versions)) versions.push(v);

    let statCount = 0;
    for (const [sk, stat] of appStats.entries()) {
      if (matchedStatKeys.has(sk)) continue;
      const sName = String(stat.name || "").trim().toLowerCase();
      const sPkg = String(stat.pkg || "").trim().toLowerCase();
      if (
        sk === key
        || (rawPkg && sPkg === rawPkg.toLowerCase())
        || (!rawPkg && rawName && sName === rawName.toLowerCase())
      ) {
        matchedStatKeys.add(sk);
        statCount += stat.count;
        for (const v of stat.versions) versions.push(v);
      }
    }
    seenAppKeys.add(key);
    if (rawPkg) seenAppKeys.add(rawPkg);
    if (rawName) seenAppKeys.add(rawName.toLowerCase());

    upsertApp({
      id: a?.id || key,
      name: rawName,
      pkg: rawPkg,
      versions,
      pinned: a?.pinned_version ? String(a.pinned_version) : "",
      count: typeof a?.activity_count === "number" ? a.activity_count : statCount,
    });
  }
  for (const [k, stat] of appStats.entries()) {
    if (matchedStatKeys.has(k)) continue;
    if (seenAppKeys.has(k) && !stat.count) continue;
    upsertApp({
      id: k,
      name: stat.name,
      pkg: stat.pkg,
      versions: Array.from(stat.versions),
      pinned: "",
      count: stat.count,
    });
  }
  const mergedApps = Array.from(mergedByName.values()).map((rec) => ({
    ...rec,
    versions: Array.from(rec.versions),
  }));
  mergedApps.sort((a, b) => b.count - a.count || a.name.localeCompare(b.name));

  // Derive Acquisition & Session Metadata
  let firstTs = "";
  let lastTs = "";
  let evidenceCount = 0;
  for (const e of entryList) {
    const ts = e?.started_at || e?.recorded_at || "";
    if (ts) {
      if (!firstTs || String(ts) < firstTs) firstTs = String(ts);
      if (!lastTs || String(ts) > lastTs) lastTs = String(ts);
    }
    if (Array.isArray(e?.evidence_refs)) evidenceCount += e.evidence_refs.length;
    else if (typeof e?.evidence_count === "number") evidenceCount += e.evidence_count;
  }
  const pMeta = activeSession ? (purposeMeta(activeSession.dataset_purpose) || defaultPurposeMeta(activeSession.dataset_purpose)) : null;
  const envSummary = activeSession?.environment_snapshot
    ? (typeof activeSession.environment_snapshot === "string"
        ? activeSession.environment_snapshot
        : (activeSession.environment_snapshot.summary || activeSession.environment_snapshot.host || activeSession.environment_snapshot.label || "Captured"))
    : (activeSession?.env_summary || "Standard host capture");

  const editPencilSvg = `<svg viewBox="0 0 16 16" width="12" height="12" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M11.5 2.5l2 2L5 13H3v-2l8.5-8.5z"/></svg>`;

  el.innerHTML = `
    <div class="ov-gtd-head">
      <div class="ov-gtd-head-left">
        <span class="ov-gtd-title">Dataset overview</span>
        <span class="ov-pill is-accent">Ground truth</span>
        <span class="ov-pill is-slate">${devList.length} ${devList.length === 1 ? "phone" : "phones"}</span>
        <span class="ov-pill is-slate">${mergedApps.length} ${mergedApps.length === 1 ? "app" : "apps"}</span>
        <span class="ov-pill is-slate">${runList.length} ${runList.length === 1 ? "run" : "runs"}</span>
      </div>
      <button type="button" class="ov-btn ov-btn-ghost ov-btn-xs" data-ov-action="toggle-gtd" aria-label="Collapse dataset overview">Hide ▴</button>
    </div>
    <div class="ov-gtd-grid">
      <!-- Card 1: Phones -->
      <section class="ov-gtd-card" aria-label="Phones">
        <h3 class="ov-gtd-card-title">Phones</h3>
        <div class="ov-gtd-card-body">
          ${devList.length ? devList.map((d) => {
            const devId = String(d?.id || "");
            const title = formatDeviceTitle(d, aliasCounts);
            const model = d?.model || d?.hardware_model || "";
            const serial = d?.serial || d?.adb_serial || "";
            const transport = d?.transport || d?.connection || "";
            const isWirelessEndpoint = /^\d{1,3}(?:\.\d{1,3}){3}:\d+$/.test(String(serial).trim());
            const serialLabel = serial ? (isWirelessEndpoint ? `Endpoint ${serial}` : `SN ${serial}`) : "";
            const metaParts = [model, serialLabel, transport].filter(Boolean);
            return `
              <div class="ov-gtd-device-row">
                <div class="ov-gtd-row-top">
                  <span class="ov-gtd-name" title="${esc(title)}">${esc(title)}</span>
                  <button type="button" class="ov-edit-alias-btn" data-ov-edit-alias="${esc(devId)}" title="Edit phone name" aria-label="Edit name for ${esc(title)}">
                    ${editPencilSvg}
                  </button>
                </div>
                <div class="ov-gtd-meta">${metaParts.length ? esc(metaParts.join(" · ")) : "No hardware details recorded"}</div>
              </div>
            `;
          }).join("") : `<div class="ov-gtd-empty">No phones registered in this dataset.</div>`}
        </div>
      </section>

      <!-- Card 2: OS & platform -->
      <section class="ov-gtd-card" aria-label="OS and platform">
        <h3 class="ov-gtd-card-title">OS &amp; platform</h3>
        <div class="ov-gtd-card-body">
          ${osRows.length ? osRows.map((o) => `
            <div class="ov-gtd-kv-item">
              <div class="ov-gtd-row-top">
                <span class="ov-gtd-name">${esc(o.platform)}${o.osVersion ? ` ${esc(o.osVersion)}` : ""}</span>
                <span class="ov-pill is-slate">${o.deviceCount} ${o.deviceCount === 1 ? "phone" : "phones"}</span>
              </div>
              <div class="ov-gtd-meta">${o.build ? `Build ${esc(o.build)}` : "Build identifier unavailable"}</div>
            </div>
          `).join("") : `<div class="ov-gtd-empty">Platform details pending phone capture.</div>`}
          <div class="ov-gtd-divider"></div>
          <div class="ov-gtd-kv-line">
            <span class="ov-gtd-label" title="Each phone baseline starts after a phone reset or clock change so timestamps never mix across wipes.">Active phone baselines</span>
            <span class="ov-pill is-accent" title="Each phone baseline starts after a phone reset or clock change so timestamps never mix across wipes.">${activeEpochs}</span>
          </div>
          <div class="ov-gtd-kv-line">
            <span class="ov-gtd-label">Time zone</span>
            <span class="ov-gtd-mono">${esc(timezone)}</span>
          </div>
        </div>
      </section>

      <!-- Card 3: Application inventory -->
      <section class="ov-gtd-card" aria-label="Application inventory">
        <h3 class="ov-gtd-card-title">Application inventory</h3>
        <div class="ov-gtd-card-body">
          ${mergedApps.length ? mergedApps.slice(0, 8).map((a) => {
            const verLabel = a.versions.length ? a.versions.map((v) => `v${v.replace(/^v/i, "")}`).join(", ") : "unversioned";
            const pinOk = a.pinned && a.versions.includes(a.pinned.replace(/^v/i, ""));
            const pinMismatch = a.pinned && a.versions.length > 0 && !pinOk;
            return `
              <div class="ov-gtd-app-row">
                <span class="ov-gtd-app-icon">${safeAppIcon(a.id, a.name)}</span>
                <div class="ov-gtd-app-info">
                  <div class="ov-gtd-row-top">
                    <span class="ov-gtd-name" title="${esc(a.name)}">${esc(a.name)}</span>
                    <span class="ov-gtd-count" title="Recorded activities">${a.count}</span>
                  </div>
                  <div class="ov-gtd-meta">
                    ${a.pkg ? `<span class="ov-gtd-mono" title="${esc(a.pkg)}">${esc(a.pkg)}</span> · ` : ""}<span>${esc(verLabel)}</span>
                    ${pinMismatch ? ` <span class="ov-pill is-warn" title="Differs from pinned version ${esc(a.pinned)}">pin ≠</span>` : ""}
                    ${pinOk ? ` <span class="ov-pill is-good" title="Matches pinned version">pinned</span>` : ""}
                  </div>
                </div>
              </div>
            `;
          }).join("") : `<div class="ov-gtd-empty">No applications observed yet.</div>`}
          ${mergedApps.length > 8 ? `<div class="ov-gtd-meta">+ ${mergedApps.length - 8} more applications in journal</div>` : ""}
        </div>
      </section>

      <!-- Card 4: Acquisition & session -->
      <section class="ov-gtd-card" aria-label="Acquisition and session metadata">
        <h3 class="ov-gtd-card-title">Acquisition &amp; session</h3>
        <div class="ov-gtd-card-body">
          <div class="ov-gtd-row-top">
            <span class="ov-gtd-name" title="${esc(activeSession?.name || activeSession?.id || "All sessions")}">${esc(activeSession?.name || activeSession?.id || "All recorded sessions")}</span>
            ${pMeta ? `<span class="ov-pill is-${esc(pMeta.tone)}">${esc(pMeta.label)}</span>` : `<span class="ov-pill is-slate">Idle</span>`}
          </div>
          <div class="ov-gtd-kv-line">
            <span class="ov-gtd-label">Environment</span>
            <span class="ov-gtd-val" title="${esc(envSummary)}">${esc(envSummary)}</span>
          </div>
          <div class="ov-gtd-kv-line ov-gtd-window-line">
            <span class="ov-gtd-label">Window</span>
            ${firstTs ? `<span class="ov-gtd-window-stack">
              <span class="ov-gtd-mono">${esc(formatShortTs(firstTs, timezone))}</span>
              <span class="ov-gtd-mono">→ ${esc(formatShortTs(lastTs || firstTs, timezone))}</span>
            </span>` : `<span class="ov-gtd-mono">—</span>`}
          </div>
          <div class="ov-gtd-kv-line">
            <span class="ov-gtd-label">Entries / evidence</span>
            <span class="ov-gtd-mono"><strong>${entryList.length}</strong> entries · <strong>${evidenceCount}</strong> artefacts</span>
          </div>
        </div>
      </section>
    </div>
  `;
}

/**
 * Render the View & layout popover contents.
 * Houses power options cleanly so the main toolbar stays ultra-calm.
 */
export function renderSettingsPopover({
  esc = defaultEsc,
  popoverEl,
  prefs = {},
  columns = [],
  timezone = "Europe/London",
  tz = "",
  tzLabel = "",
  timezones = [],
  tzList = [],
  viewMode = "ledger",
  sortMode = "physical",
  activeSession = null,
} = {}) {
  if (!popoverEl) return;

  const theme = prefs?.theme || "auto";
  const rawDensity = String(prefs?.density || "clean").toLowerCase();
  const density = rawDensity === "compact" ? "clean" : rawDensity;
  const activeView = viewMode || "ledger";
  const isCausal = String(sortMode || "").toLowerCase() === "causal";
  const hoverPreview = Boolean(prefs?.hover_preview);
  const showAudit = Boolean(prefs?.show_system_audit);
  const showRetracted = Boolean(prefs?.show_retracted);
  const hideArchivedEpochs = Boolean(prefs?.hide_archived_epochs);
  const hideSkipped = Boolean(prefs?.hide_skipped);
  const hiddenCols = prefs?.hidden_columns;

  const tzDisplay = tzLabel || tz || timezone || "Europe/London";
  void timezones;
  void tzList;

  popoverEl.innerHTML = `
    <div class="ov-settings-head">
      <strong>View &amp; layout</strong>
      <button type="button" class="ov-btn ov-btn-ghost ov-btn-xs" data-ov-close-settings="1" aria-label="Close view and layout menu">×</button>
    </div>

    <div class="ov-settings-sec">
      <div class="ov-settings-title">Row density</div>
      <div class="ov-seg ov-seg-full" role="group" aria-label="Row density">
        ${[
          { id: "clean", label: "Compact" },
          { id: "detailed", label: "Detailed" },
          { id: "technical", label: "Technical" },
        ].map((d) => `
          <button type="button" class="ov-seg-btn" data-ov-set-density="${d.id}" aria-pressed="${density === d.id ? "true" : "false"}">${d.label}</button>
        `).join("")}
      </div>
    </div>

    <div class="ov-settings-sec">
      <div class="ov-settings-title">Layout</div>
      <div class="ov-seg ov-seg-full" role="group" aria-label="Layout">
        ${[
          { id: "ledger", label: "Ledger" },
          { id: "runs", label: "Run-Step" },
          { id: "apps", label: "App-Grouped" },
        ].map((v) => `
          <button type="button" class="ov-seg-btn" data-ov-view="${v.id}" aria-pressed="${activeView === v.id ? "true" : "false"}">${v.label}</button>
        `).join("")}
      </div>
    </div>

    <div class="ov-settings-sec">
      <div class="ov-settings-title">Order</div>
      <div class="ov-seg ov-seg-full" role="group" aria-label="Entry order">
        <button type="button" class="ov-seg-btn" data-ov-action="toggle-sort" data-ov-sort="physical" aria-pressed="${isCausal ? "false" : "true"}">Time order</button>
        <button type="button" class="ov-seg-btn" data-ov-action="toggle-sort" data-ov-sort="causal" aria-pressed="${isCausal ? "true" : "false"}">Linked order</button>
      </div>
    </div>

    <div class="ov-settings-sec">
      <div class="ov-settings-title">Theme</div>
      <div class="ov-seg ov-seg-full" role="group" aria-label="Theme">
        ${["light", "dark", "auto"].map((t) => `
          <button type="button" class="ov-seg-btn" data-ov-set-theme="${t}" aria-pressed="${theme === t ? "true" : "false"}">${t[0].toUpperCase() + t.slice(1)}</button>
        `).join("")}
      </div>
    </div>

    <div class="ov-settings-sec">
      <div class="ov-settings-title">Time zone</div>
      <div class="ov-settings-tz-row">
        <span class="ov-settings-tz-val" id="ov-settings-tz-label">${esc(tzDisplay)}</span>
        <button type="button" class="ov-btn ov-btn-xs" data-ov-action="open-global-settings">Change in Settings…</button>
      </div>
      <div class="ov-settings-hint">Applies across Build, Journal, and exports.</div>
    </div>

    <div class="ov-settings-sec">
      <div class="ov-settings-title">Tools</div>
      <div class="ov-settings-tools">
        <button type="button" class="ov-btn ov-btn-sm" data-ov-action="open-gtd-modal">Dataset overview…</button>
        ${activeSession
          ? `<button type="button" class="ov-btn ov-btn-sm ov-btn-live" data-ov-action="stop-session">Stop recording</button>`
          : `<button type="button" class="ov-btn ov-btn-sm" data-ov-action="start-session">Start session…</button>`}
      </div>
    </div>

    <div class="ov-settings-sec">
      <div class="ov-settings-title">Display options</div>
      <label class="ov-check-row"><input type="checkbox" id="ov-set-hover"${hoverPreview ? " checked" : ""}> Hover previews for evidence</label>
      <label class="ov-check-row"><input type="checkbox" id="ov-set-audit"${showAudit ? " checked" : ""}> Show system events</label>
      <label class="ov-check-row"><input type="checkbox" id="ov-set-retracted"${showRetracted ? " checked" : ""}> Show removed entries</label>
      <label class="ov-check-row"><input type="checkbox" id="ov-set-hide-archived"${hideArchivedEpochs ? " checked" : ""}> Hide archived phone lifecycles</label>
      <label class="ov-check-row"><input type="checkbox" id="ov-set-hide-skipped"${hideSkipped ? " checked" : ""}> Hide not-run (skipped) entries</label>
    </div>

    <div class="ov-settings-sec">
      <div class="ov-settings-title-row">
        <div class="ov-settings-title">Visible columns</div>
        <button type="button" class="ov-btn ov-btn-ghost ov-btn-xs" data-ov-action="reset-col-order">Reset columns</button>
      </div>
      <div class="ov-col-checklist">
        ${asArray(columns).map((c) => `
          <label class="ov-check-row">
            <input type="checkbox" data-ov-col-toggle="${esc(c.id)}"${!isHiddenColumn(hiddenCols, c.id) ? " checked" : ""}>
            <span>${esc(c.label || c.id)}</span>
          </label>
        `).join("")}
      </div>
    </div>
  `;
}

/**
 * Render the pagination bar and honest result banner directly above the status bar.
 */
export function renderPaginationBar({
  esc = defaultEsc,
  el,
  page = 1,
  pageSize = 100,
  totalRows = 0,
  filteredTotal = 0,
  returnedCount = 0,
  loading = false,
  error = "",
  isFiltered = false,
  snapshotMaxSeq = null,
} = {}) {
  if (!el) return;
  const errMsg = String(error || "").trim();
  const totalN = Math.max(0, Number(totalRows || 0));
  const filtN = Math.max(0, Number(filteredTotal || 0));
  const sizeN = Math.max(1, Number(pageSize || 100));
  const totalPages = Math.max(1, Math.ceil(filtN / sizeN));
  const pageN = Math.max(1, Math.min(totalPages, Number(page || 1)));
  const retN = Math.max(0, Number(returnedCount || 0));
  const showBar = Boolean(errMsg || totalN > 0 || filtN > 0 || loading);
  el.hidden = !showBar;
  if (!showBar) {
    el.innerHTML = "";
    return;
  }

  let bannerHtml;
  if (errMsg) {
    bannerHtml = `<span class="ov-page-banner is-error" role="alert">Query failed — results not shown (${esc(errMsg)})</span>`;
  } else if (loading && retN === 0) {
    bannerHtml = `<span class="ov-page-banner" role="status">Loading activities…</span>`;
  } else if (filtN === 0) {
    bannerHtml = totalN > 0
      ? `<span class="ov-page-banner">Showing <strong>0</strong> matching activities · ${totalN.toLocaleString()} total activities</span>`
      : `<span class="ov-page-banner">Showing <strong>0</strong> activities</span>`;
  } else {
    const startIdx = Math.min(filtN, (pageN - 1) * sizeN + 1);
    const endIdx = Math.min(Math.max(startIdx, startIdx + Math.max(retN, 1) - 1), filtN);
    if (isFiltered || filtN !== totalN) {
      bannerHtml = `<span class="ov-page-banner">Showing <strong>${startIdx.toLocaleString()}–${endIdx.toLocaleString()}</strong> of <strong>${filtN.toLocaleString()}</strong> matching activities · ${totalN.toLocaleString()} total activities</span>`;
    } else {
      bannerHtml = `<span class="ov-page-banner">Showing <strong>${startIdx.toLocaleString()}–${endIdx.toLocaleString()}</strong> of <strong>${totalN.toLocaleString()}</strong> activities</span>`;
    }
  }

  const prevDisabled = loading || Boolean(errMsg) || pageN <= 1;
  const nextDisabled = loading || Boolean(errMsg) || pageN >= totalPages;
  const snapTitle = snapshotMaxSeq !== null && snapshotMaxSeq !== undefined
    ? `View frozen at entry #${snapshotMaxSeq} to prevent duplicates. Select Refresh for newer entries.`
    : "Reload latest entries from database.";

  el.innerHTML = `
    <div class="ov-page-left">${bannerHtml}</div>
    <div class="ov-page-right">
      <label class="ov-page-size-wrap" for="ov-page-size">
        <span>Rows</span>
        <select class="ov-select ov-page-size" id="ov-page-size" aria-label="Rows per page"${loading ? " disabled" : ""}>
          ${[50, 100, 250, 500].map((n) => `<option value="${n}"${n === sizeN ? " selected" : ""}>${n}</option>`).join("")}
        </select>
      </label>
      <div class="ov-page-controls">
        <button type="button" class="ov-btn ov-btn-xs" data-ov-page="first"${prevDisabled ? " disabled" : ""} aria-label="First page">«</button>
        <button type="button" class="ov-btn ov-btn-xs" data-ov-page="prev"${prevDisabled ? " disabled" : ""} aria-label="Previous page">Prev</button>
        <span class="ov-page-indicator">Page <strong>${pageN.toLocaleString()}</strong> of <strong>${totalPages.toLocaleString()}</strong></span>
        <button type="button" class="ov-btn ov-btn-xs" data-ov-page="next"${nextDisabled ? " disabled" : ""} aria-label="Next page">Next</button>
        <button type="button" class="ov-btn ov-btn-xs" data-ov-page="last"${nextDisabled ? " disabled" : ""} aria-label="Last page">»</button>
        <button type="button" class="ov-btn ov-btn-xs" data-ov-action="refresh" title="${esc(snapTitle)}" aria-label="Refresh journal">Refresh</button>
      </div>
    </div>
  `;
}

/**
 * Render the slim single bottom status bar.
 */
export function renderStatusBar({
  esc = defaultEsc,
  el,
  entries = [],
  total = 0,
  filteredTotal,
  selectedCount = 0,
  sortMode = "physical",
  recordScope = "effective_only",
  tz = "Europe/London",
  liveClock = "",
  clockCount = 0,
  showAudit = false,
  error = "",
} = {}) {
  if (!el) return;

  const shown = Array.isArray(entries) ? entries.length : Number(entries || 0);
  const grandTotal = Number(total || 0);
  const filtTotal = filteredTotal !== undefined && filteredTotal !== null ? Number(filteredTotal) : grandTotal;
  const orderLabel = String(sortMode || "").toLowerCase() === "causal" ? "Linked order" : "Time order";
  const rawScope = String(recordScope || "all").trim().toLowerCase().replace(/\s+/g, "_");
  const scopeLabelMap = {
    effective_only: "Current versions",
    latest_revisions: "Current versions",
    all_revisions: "All versions",
    include_revisions: "All versions",
    include_superseded: "All versions",
    revisions: "All versions",
    retracted_only: "Removed only",
    practitioner: "Practitioner review",
    all: "All records",
    audit: "System events",
    system_audit: "System events",
  };
  const scopeText = scopeLabelMap[rawScope] || String(recordScope || "All records").replace(/_/g, " ");
  const tzDisplay = tz || "Europe/London";
  const selN = Number(selectedCount || 0);
  const clockN = Number(clockCount || 0);
  const metricHtml = error
    ? `<span class="ov-status-metric is-error"><strong>Error</strong> loading journal</span>`
    : `<span class="ov-status-metric"><strong>${shown.toLocaleString()}</strong>${filtTotal !== shown ? ` / ${filtTotal.toLocaleString()}` : ""} of ${grandTotal.toLocaleString()} entries</span>`;

  el.innerHTML = `
    <div class="ov-status-left">
      ${metricHtml}
      <span class="ov-status-sep" aria-hidden="true">·</span>
      <span>${esc(orderLabel)}</span>
      <span class="ov-status-sep" aria-hidden="true">·</span>
      <span>Showing: ${esc(scopeText)}</span>
      <span class="ov-status-sep" aria-hidden="true">·</span>
      <span>${esc(tzDisplay)}</span>
      <span id="ov-live-clock" class="ov-live-clock puma-num" title="Current Journal reference time">${esc(liveClock)}</span>
      ${showAudit ? `<span class="ov-status-sep" aria-hidden="true">·</span><span class="ov-status-flag">System events visible</span>` : ""}
      ${clockN > 0 ? `<span class="ov-status-sep" aria-hidden="true">·</span><span class="ov-status-warn">⚠ ${clockN} clock mismatch</span>` : ""}
      ${selN > 0 ? `<span class="ov-status-sep" aria-hidden="true">·</span><span class="ov-status-accent">Selected: <strong class="puma-num">${selN}</strong></span>` : ""}
    </div>
    <div class="ov-status-right">
      <span class="ov-status-hint">Keys: <kbd class="ov-kbd">j</kbd>/<kbd class="ov-kbd">k</kbd> step · <kbd class="ov-kbd">Space</kbd> select · <kbd class="ov-kbd">\\</kbd> inspector · <kbd class="ov-kbd">Ctrl+K</kbd> palette</span>
    </div>
  `;
}

function parseEntryTimeMs(entry) {
  const raw = entry?.started_at || entry?.recorded_at || "";
  if (!raw) return NaN;
  const ms = Date.parse(raw);
  return Number.isFinite(ms) ? ms : NaN;
}

function formatRulerClock(ms, tz) {
  if (!Number.isFinite(ms)) return "—";
  try {
    const d = new Date(ms);
    const opts = { hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false };
    if (tz && tz !== "local") opts.timeZone = tz;
    const str = new Intl.DateTimeFormat("en-GB", opts).format(d);
    return str.replace(/^24:/, "00:");
  } catch {
    return new Date(ms).toISOString().slice(11, 19);
  }
}

function formatSpanRange(minMs, maxMs, tz) {
  if (!Number.isFinite(minMs) || !Number.isFinite(maxMs)) return "";
  const shortTz = !tz || tz === "UTC" ? "UTC" : (tz === "Europe/London" ? "UK" : tz.split("/").pop().replace(/_/g, " "));
  const a = formatRulerClock(minMs, tz).slice(0, 5);
  const b = formatRulerClock(maxMs, tz).slice(0, 5);
  return `${a} – ${b} (${shortTz})`;
}

function classifyTimelineBarTone(entry) {
  if (entry?.effective_retracted || entry?.retracted) return "retracted";
  const ro = String(entry?.run_outcome || entry?.execution_outcome || "").trim().toLowerCase();
  const po = String(entry?.effective_practitioner_outcome || entry?.practitioner_outcome || "").trim().toLowerCase();
  if (ro === "failed" || ro === "error" || ro === "timeout" || po === "failed") return "failed";
  if (ro === "running" || ro === "pending") return "running";
  if (ro === "partial" || ro === "uncertain" || ro === "inconclusive" || po === "partial") return "partial";
  if (entry?.entry_kind === "manual_activity" || ro === "manual") return "manual";
  if (ro === "skipped" || ro === "not_attempted" || ro === "not_executed" || ro === "cancelled") return "skipped";
  return "passed";
}

function timelineBarLabel(entry) {
  return String(
    entry?.effective_action_label
    || entry?.effective_intended_activity
    || entry?.action_label
    || entry?.intended_activity
    || entry?.action_id
    || "Activity",
  ).trim();
}

function timelineNoteText(entry) {
  const err = String(entry?.error || entry?.error_message || entry?.failure_reason || "").trim();
  if (err) return err;
  const note = String(entry?.effective_note ?? entry?.practitioner_note ?? "").trim();
  if (note) return note;
  const params = entry?.effective_parameters ?? entry?.parameters;
  if (params && typeof params === "object") {
    const msg = params.message || params.message_text || params.text || params.body || params.url || params.recipient;
    if (msg) return String(msg).trim();
  }
  return "";
}

const PHONE_SVG_ICON = `<svg width="13" height="13" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="4" y="1.5" width="8" height="13" rx="1.6"/><path d="M7.2 12h1.6"/></svg>`;
const DOC_SVG_ICON = `<svg width="15" height="15" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9.5 1.75H4a1.25 1.25 0 0 0-1.25 1.25v10A1.25 1.25 0 0 0 4 14.25h8a1.25 1.25 0 0 0 1.25-1.25V5.5L9.5 1.75Z"/><path d="M9.5 1.75V5.5h3.75M5.5 8.25h5M5.5 11h3.5"/></svg>`;
const LINK_SVG_ICON = `<svg width="13" height="13" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6.8 9.2a3 3 0 0 0 4.24 0l2-2a3 3 0 0 0-4.24-4.24l-1.1 1.1"/><path d="M9.2 6.8a3 3 0 0 0-4.24 0l-2 2a3 3 0 1 0 4.24 4.24l1.1-1.1"/></svg>`;

/**
 * Render the Run/Scope Header Bar, Sub-view Tabs (Timeline | Steps | Messages | Artifacts),
 * Zoom controls, and Synchronized Multi-Track Device Swimlane Timeline with Golden Yellow
 * playhead scrubber.
 */
export function renderTimelinePanel({
  esc = defaultEsc,
  el,
  entries = [],
  allEntriesCount = 0,
  activeRun = null,
  activeSession = null,
  focusedEntryId = "",
  subView = "timeline",
  zoom = 1,
  collapsed = false,
  playheadMs = null,
  timezone = "UTC",
  deviceLabelById = null,
  failedFilterActive = false,
} = {}) {
  if (!el) return;
  const rows = asArray(entries);
  const totalCount = Math.max(rows.length, Number(allEntriesCount || 0));

  // Derive scope title
  let scopeTitle = "Journal · All activity";
  if (activeRun) {
    const rName = activeRun.scenario_name || activeRun.name || activeRun.id || "Run";
    const rNum = activeRun.run_number || activeRun.seq || "";
    scopeTitle = rNum ? `Run ${String(rNum).padStart(3, "0")} · ${rName}` : String(rName);
  } else if (activeSession) {
    scopeTitle = activeSession.name || activeSession.id || "Recording session";
  } else if (rows.length && rows[0]?.scenario_name) {
    const uniqueScenarios = new Set(rows.map((r) => r?.scenario_name).filter(Boolean));
    if (uniqueScenarios.size === 1) {
      scopeTitle = Array.from(uniqueScenarios)[0];
    }
  }

  // Count failed checks (splitting unreviewed vs already-reviewed) & unique devices & time span
  let failedCount = 0;
  let unreviewedFailedCount = 0;
  const laneMap = new Map();
  let minMs = Infinity;
  let maxMs = -Infinity;
  const timedRows = [];

  for (const row of rows) {
    const tone = classifyTimelineBarTone(row);
    if (tone === "failed") {
      failedCount += 1;
      const po = String(row?.effective_practitioner_outcome || row?.practitioner_outcome || "").trim().toLowerCase();
      if (!po || po === "unreviewed") unreviewedFailedCount += 1;
    }
    const tMs = parseEntryTimeMs(row);
    const durMs = Math.max(0, Number(row?.duration_ms || 0));
    if (Number.isFinite(tMs)) {
      if (tMs < minMs) minMs = tMs;
      if (tMs + durMs > maxMs) maxMs = tMs + durMs;
      timedRows.push({ row, tMs, durMs, tone });
    }
    const devId = String(row?.device_id || "__host__").trim() || "__host__";
    const resolvedLabel = (deviceLabelById && typeof deviceLabelById.get === "function" ? deviceLabelById.get(devId) : "")
      || row?.device_display_label
      || row?.device_label
      || (devId === "__host__" ? "Workbench" : devId);
    if (!laneMap.has(devId)) {
      laneMap.set(devId, { id: devId, label: String(resolvedLabel), items: [] });
    }
    if (Number.isFinite(tMs)) {
      laneMap.get(devId).items.push({ row, tMs, durMs, tone });
    }
  }

  const deviceCount = laneMap.size;
  const spanLabel = Number.isFinite(minMs) && Number.isFinite(maxMs) ? formatSpanRange(minMs, maxMs, timezone) : "";
  const shortTz = !timezone || timezone === "UTC"
    ? "UTC"
    : (timezone === "Europe/London" ? "UK" : timezone.split("/").pop().replace(/_/g, " "));

  const subTabs = [
    { id: "timeline", label: "Timeline" },
    { id: "steps", label: "Steps" },
    { id: "messages", label: "Messages" },
    { id: "artifacts", label: "Artifacts" },
    { id: "environment", label: "Environment" },
  ];

  const zoomSafe = Math.max(0.5, Math.min(4, Number(zoom) || 1));
  const zoomLabel = `${Number.isInteger(zoomSafe) ? zoomSafe : zoomSafe.toFixed(1)}x`;

  // Compute time domain for swimlanes
  let timelineTrackHtml = "";
  const showTracks = subView === "timeline" && !collapsed && timedRows.length > 0;
  if (showTracks) {
    const rawSpan = Math.max(1000, maxMs - minMs);
    const padMs = Math.max(1000, Math.round(rawSpan * 0.04));
    const domainStart = minMs - padMs;
    const domainEnd = maxMs + padMs;
    const domainSpan = Math.max(1000, domainEnd - domainStart);

    // Determine active playhead timestamp
    const hasExplicitPlayhead = playheadMs !== null && playheadMs !== undefined && playheadMs !== "" && Number.isFinite(Number(playheadMs));
    let activePlayMs = hasExplicitPlayhead ? Number(playheadMs) : NaN;
    if (!Number.isFinite(activePlayMs) && focusedEntryId) {
      const focused = timedRows.find((t) => String(t.row?.id) === String(focusedEntryId));
      if (focused) activePlayMs = focused.tMs;
    }
    if (!Number.isFinite(activePlayMs)) {
      const firstFailed = timedRows.find((t) => t.tone === "failed");
      activePlayMs = firstFailed ? firstFailed.tMs : timedRows[0].tMs;
    }
    const playPct = Math.max(1, Math.min(99, ((activePlayMs - domainStart) / domainSpan) * 100));
    const playClock = formatRulerClock(activePlayMs, timezone);

    // Build 6 evenly spaced ruler ticks
    const tickCount = 6;
    const ticks = [];
    for (let i = 0; i < tickCount; i += 1) {
      const pct = (i / (tickCount - 1)) * 100;
      const tickMs = domainStart + (domainSpan * i) / (tickCount - 1);
      ticks.push({ pct, label: formatRulerClock(tickMs, timezone) });
    }

    const lanes = Array.from(laneMap.values()).filter((l) => l.items.length > 0);
    const trackMinWidthPct = Math.round(zoomSafe * 100);

    const gridLinesHtml = ticks.map((t) => `<span class="ov-tl-gridline" style="left:${t.pct.toFixed(2)}%;"></span>`).join("");

    const MAX_SUB_ROWS = 3;
    const SUB_ROW_GAP_PCT = 0.6;
    const lanesHtml = lanes.map((lane) => {
      lane.items.sort((a, b) => a.tMs - b.tMs);
      const subRowEnds = [];
      const packedBars = lane.items.map((item) => {
        const rawLeftPct = ((item.tMs - domainStart) / domainSpan) * 100;
        const rawWidthPct = item.durMs > 0 ? (item.durMs / domainSpan) * 100 : 12;
        const widthPct = Math.max(8, Math.min(98.6, rawWidthPct));
        const leftPct = Math.max(0.4, Math.min(99.5 - widthPct, rawLeftPct));
        const endPct = leftPct + widthPct;
        let subRow = -1;
        for (let r = 0; r < subRowEnds.length; r += 1) {
          if (leftPct >= subRowEnds[r] + SUB_ROW_GAP_PCT) {
            subRow = r;
            break;
          }
        }
        if (subRow === -1) {
          if (subRowEnds.length < MAX_SUB_ROWS) {
            subRow = subRowEnds.length;
            subRowEnds.push(endPct);
          } else {
            subRow = 0;
            for (let r = 1; r < subRowEnds.length; r += 1) {
              if (subRowEnds[r] < subRowEnds[subRow]) subRow = r;
            }
            subRowEnds[subRow] = Math.max(subRowEnds[subRow], endPct);
          }
        } else {
          subRowEnds[subRow] = Math.max(subRowEnds[subRow], endPct);
        }
        return { item, leftPct, widthPct, subRow };
      });
      const subRowCount = Math.max(1, subRowEnds.length);
      const trackHeightPx = 4 + subRowCount * 26;
      const barsHtml = packedBars.map(({ item, leftPct, widthPct, subRow }) => {
        const isSelected = String(item.row?.id || "") === String(focusedEntryId || "");
        const label = timelineBarLabel(item.row);
        const prefix = item.tone === "failed" ? '<span class="ov-tl-bar-ico" aria-hidden="true">✕</span>' : "";
        const titleStr = `${label} · ${formatRulerClock(item.tMs, timezone)} (${shortTz})`;
        return `<button type="button" class="ov-tl-bar is-${esc(item.tone)}${isSelected ? " is-selected" : ""}" style="left:${leftPct.toFixed(2)}%;width:${widthPct.toFixed(2)}%;top:${4 + subRow * 26}px;--ov-tl-subrow:${subRow};" data-ov-tl-entry="${esc(item.row.id)}" data-ov-tl-ts="${Math.round(item.tMs)}" data-ov-tl-subrow="${subRow}" title="${esc(titleStr)}" aria-pressed="${isSelected ? "true" : "false"}">${prefix}<span class="ov-tl-bar-text">${esc(label)}</span></button>`;
      }).join("");

      // Collect up to 2 non-overlapping salient annotations per lane for the Notes sub-row
      const noteCandidates = [];
      for (const item of lane.items) {
        const txt = timelineNoteText(item.row);
        if (!txt) continue;
        const prio = item.tone === "failed" ? 0 : (item.tone === "partial" ? 1 : 2);
        noteCandidates.push({
          id: item.row.id,
          tMs: item.tMs,
          tone: item.tone,
          prio,
          text: txt.length > 48 ? `${txt.slice(0, 47)}…` : txt,
          leftPct: Math.max(1, Math.min(62, ((item.tMs - domainStart) / domainSpan) * 100)),
        });
      }
      noteCandidates.sort((a, b) => a.prio - b.prio || a.tMs - b.tMs);
      const noteItems = [];
      for (const cand of noteCandidates) {
        if (noteItems.some((kept) => Math.abs(kept.leftPct - cand.leftPct) < 34)) continue;
        noteItems.push(cand);
        if (noteItems.length >= 2) break;
      }
      noteItems.sort((a, b) => a.leftPct - b.leftPct);

      const notesHtml = noteItems.map((n) => `
        <button type="button" class="ov-tl-note-chip is-${esc(n.tone)}" style="left:${n.leftPct.toFixed(2)}%;" data-ov-tl-entry="${esc(n.id)}" data-ov-tl-ts="${Math.round(n.tMs)}" title="${esc(n.text)}">
          <span class="ov-tl-note-dot" aria-hidden="true"></span>
          <span class="ov-tl-note-text">${esc(n.text)}</span>
        </button>
      `).join("");

      return `
        <div class="ov-tl-lane">
          <div class="ov-tl-lane-head" title="${esc(lane.label)}">
            <span class="ov-tl-lane-icon">${PHONE_SVG_ICON}</span>
            <span class="ov-tl-lane-name">${esc(lane.label)}</span>
          </div>
          <div class="ov-tl-lane-body">
            <div class="ov-tl-track" style="--ov-tl-subrows:${subRowCount};height:${trackHeightPx}px;" data-ov-tl-scrub="1" data-ov-tl-subrows="${subRowCount}" data-domain-start="${Math.round(domainStart)}" data-domain-end="${Math.round(domainEnd)}">
              ${gridLinesHtml}
              ${barsHtml}
            </div>
            <div class="ov-tl-notes-row">
              <span class="ov-tl-notes-label">Notes</span>
              <div class="ov-tl-notes-track">
                ${gridLinesHtml}
                ${notesHtml || `<span class="ov-tl-notes-empty">—</span>`}
              </div>
            </div>
          </div>
        </div>
      `;
    }).join("");

    timelineTrackHtml = `
      <div class="ov-tl-canvas-scroll">
        <div class="ov-tl-canvas" style="min-width:${trackMinWidthPct}%;" data-domain-start="${Math.round(domainStart)}" data-domain-end="${Math.round(domainEnd)}">
          <div class="ov-tl-ruler-row">
            <div class="ov-tl-ruler-spacer"></div>
            <div class="ov-tl-ruler" data-ov-tl-scrub="1" data-domain-start="${Math.round(domainStart)}" data-domain-end="${Math.round(domainEnd)}">
              ${ticks.map((t) => `<span class="ov-tl-tick puma-num" style="left:${t.pct.toFixed(2)}%;"><span>${esc(t.label)}</span><span class="ov-tl-tick-tz">(${esc(shortTz)})</span></span>`).join("")}
            </div>
          </div>
          <div class="ov-tl-lanes-wrap">
            ${lanesHtml}
            <div class="ov-tl-playhead-overlay" aria-hidden="true">
              <div class="ov-tl-playhead" data-ov-tl-playhead="1" data-playhead-pct="${playPct.toFixed(2)}">
                <div class="ov-tl-playhead-pill puma-num" style="left:clamp(42px, ${playPct.toFixed(2)}%, calc(100% - 42px));">
                  <span>${esc(playClock)}</span>
                  <span class="ov-tl-playhead-tz">(${esc(shortTz)})</span>
                </div>
                <div class="ov-tl-playhead-line" style="left:${playPct.toFixed(2)}%;"></div>
              </div>
            </div>
          </div>
        </div>
      </div>
    `;
  }

  el.hidden = false;
  el.innerHTML = `
    <div class="ov-run-header">
      <div class="ov-run-header-left">
        <span class="ov-run-doc-icon" aria-hidden="true">${DOC_SVG_ICON}</span>
        <h2 class="ov-run-title puma-num" title="${esc(scopeTitle)}">${esc(scopeTitle)}</h2>
        ${failedCount > 0 ? (() => {
          const allReviewed = unreviewedFailedCount === 0;
          const label = allReviewed
            ? `${failedCount} failed · reviewed`
            : (unreviewedFailedCount < failedCount
              ? `${unreviewedFailedCount} unreviewed · ${failedCount} failed`
              : `${failedCount} ${failedCount === 1 ? "failed check" : "failed checks"}`);
          const tip = failedFilterActive
            ? "Showing failed checks — click to show all entries"
            : (allReviewed
              ? "All failed checks have been reviewed — click to filter"
              : "Click to filter to failed checks");
          return `<button type="button" class="ov-run-fail-pill${allReviewed ? " is-reviewed" : ""}${failedFilterActive ? " is-filter-active" : ""}" data-ov-action="filter-failed-checks" aria-pressed="${failedFilterActive ? "true" : "false"}" title="${esc(tip)}">${allReviewed ? '<span class="ov-fail-dot" aria-hidden="true"></span>' : '<span aria-hidden="true">✕</span>'} ${esc(label)}</button>`;
        })() : ""}
      </div>
      <div class="ov-run-header-meta puma-num">
        <span>${deviceCount} ${deviceCount === 1 ? "phone" : "phones"}</span>
        <span class="ov-run-meta-sep" aria-hidden="true">|</span>
        <span>${totalCount} ${totalCount === 1 ? "entry" : "entries"}</span>
        ${spanLabel ? `<span class="ov-run-meta-sep" aria-hidden="true">|</span><span>${esc(spanLabel)}</span>` : ""}
      </div>
    </div>
    <div class="ov-subview-bar">
      <div class="ov-subview-tabs" role="tablist" aria-label="Journal views">
        ${subTabs.map((t) => `<button type="button" class="ov-subview-tab${subView === t.id ? " is-active" : ""}" role="tab" aria-selected="${subView === t.id ? "true" : "false"}" data-ov-subview="${esc(t.id)}">${esc(t.label)}</button>`).join("")}
      </div>
      <div class="ov-subview-right">
        ${subView === "timeline" ? `
          <span class="ov-tl-zoom-label">Zoom</span>
          <div class="ov-tl-zoom-group" role="group" aria-label="Timeline zoom">
            <button type="button" class="ov-tl-zoom-btn" data-ov-tl-zoom="out" aria-label="Zoom out timeline" title="Zoom out">−</button>
            <span class="ov-tl-zoom-val puma-num">${esc(zoomLabel)}</span>
            <button type="button" class="ov-tl-zoom-btn" data-ov-tl-zoom="in" aria-label="Zoom in timeline" title="Zoom in">+</button>
          </div>
          <button type="button" class="ov-tl-fit-btn" data-ov-tl-zoom="fit" aria-label="${collapsed ? "Show timeline tracks" : "Reset timeline zoom"}" title="${collapsed ? "Show timeline tracks" : "Reset zoom to 1x"}">⛶</button>
          <button type="button" class="ov-btn ov-btn-ghost ov-btn-xs" data-ov-tl-toggle="1" aria-pressed="${collapsed ? "true" : "false"}" title="${collapsed ? "Expand timeline" : "Collapse timeline"}">${collapsed ? "Show tracks ▾" : "Hide ▴"}</button>
        ` : ""}
      </div>
    </div>
    ${timelineTrackHtml}
  `;
}

/**
 * Render the Linked Journal Section Strip directly above the entries table.
 */
export function renderJournalSectionBar({
  esc = defaultEsc,
  el,
  shownCount = 0,
  totalCount = 0,
  linkedToTimeline = true,
  resultFilter = "",
  subView = "timeline",
} = {}) {
  if (!el) return;
  const countNum = Math.max(0, Number(shownCount || 0));
  const totalNum = Math.max(countNum, Number(totalCount || 0));
  const countLabel = countNum === totalNum
    ? `${totalNum} ${totalNum === 1 ? "entry" : "entries"}`
    : `${countNum} of ${totalNum} entries`;
  const activeRes = String(resultFilter || "").trim().toLowerCase();

  el.hidden = false;
  el.innerHTML = `
    <div class="ov-jsb-left">
      <span class="ov-jsb-title">Journal</span>
      <span class="ov-jsb-dot" aria-hidden="true">·</span>
      <span class="ov-jsb-count puma-num">${esc(countLabel)}</span>
    </div>
    <div class="ov-jsb-right">
      ${subView === "timeline" ? `
        <button type="button" class="ov-jsb-link-btn${linkedToTimeline ? " is-active" : ""}" data-ov-action="toggle-timeline-link" aria-pressed="${linkedToTimeline ? "true" : "false"}" title="Keep table selection synchronized with timeline playhead">
          ${LINK_SVG_ICON}
          <span>Linked to timeline</span>
        </button>
      ` : ""}
      <select class="ov-select ov-jsb-result-select" id="ov-jsb-result-select" aria-label="Filter by result">
        <option value=""${activeRes === "" ? " selected" : ""}>All results</option>
        <option value="passed"${activeRes === "passed" ? " selected" : ""}>Passed</option>
        <option value="failed"${activeRes === "failed" ? " selected" : ""}>Failed</option>
        <option value="partial"${activeRes === "partial" ? " selected" : ""}>Partial / Inconclusive</option>
        <option value="manual"${activeRes === "manual" ? " selected" : ""}>Manual</option>
        <option value="skipped"${activeRes === "skipped" ? " selected" : ""}>Skipped</option>
      </select>
    </div>
  `;
}
