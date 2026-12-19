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
    return { label: "Ground Truth", tone: "accent" };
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

function buildOptionList(items) {
  return asArray(items).map((item) => {
    if (typeof item === "string") {
      return { value: item, label: item };
    }
    const value = item?.value ?? item?.id ?? item?.tz ?? item?.name ?? "";
    const label = item?.label ?? item?.name ?? value;
    return { value: String(value), label: String(label) };
  });
}

function isHiddenColumn(hiddenColumns, colId) {
  if (!hiddenColumns) return false;
  if (hiddenColumns instanceof Set) return hiddenColumns.has(colId);
  if (Array.isArray(hiddenColumns)) return hiddenColumns.includes(colId);
  return false;
}

/**
 * Mount the 2-bar OpenVAL journal skeleton into the workspace container.
 */
export function renderShellSkeleton(mount) {
  if (!mount) return null;
  mount.classList.add("ov-journal-root");
  mount.innerHTML = `
    <div class="ov-bar-1" id="ov-bar-1" role="region" aria-label="Session context and triage"></div>
    <div class="ov-bar-2" id="ov-bar-2" role="region" aria-label="Journal filters and views"></div>
    <div class="ov-gtd-overview" id="ov-gtd-overview" hidden role="region" aria-label="Dataset overview">
    </div>
    <div class="ov-where-drawer" id="ov-where-drawer" hidden role="region" aria-label="WHERE query editor"></div>
    <div class="ov-clock-banner" id="ov-clock-banner" hidden role="status"></div>
    <div class="ov-shell" id="ov-shell">
      <aside class="ov-tree-pane" id="ov-tree-pane" aria-label="Runs and sessions"></aside>
      <section class="ov-grid-pane" id="ov-grid-pane" aria-label="Activity journal grid">
        <div class="ov-grid-scroll" id="ov-grid-scroll"></div>
        <div class="ov-batch-bar" id="ov-batch-bar" hidden role="region" aria-label="Batch actions"></div>
        <footer class="ov-status-bar" id="ov-status-bar"></footer>
      </section>
      <aside class="ov-inspector-pane" id="ov-inspector-pane" aria-label="Forensic inspector"></aside>
    </div>
    <div class="ov-export-hub" id="ov-export-hub" hidden role="region" aria-label="Export hub"></div>
    <div id="ov-live-announcer" class="ov-sr-only" role="status" aria-live="polite" aria-atomic="true"></div>
  `;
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
        <span class="ov-gtd-title">Dataset Overview</span>
        <span class="ov-pill is-accent">Ground Truth</span>
        <span class="ov-pill is-slate">${devList.length} ${devList.length === 1 ? "device" : "devices"}</span>
        <span class="ov-pill is-slate">${mergedApps.length} ${mergedApps.length === 1 ? "app" : "apps"}</span>
        <span class="ov-pill is-slate">${runList.length} ${runList.length === 1 ? "run" : "runs"}</span>
      </div>
      <button type="button" class="ov-btn ov-btn-ghost ov-btn-xs" data-ov-action="toggle-gtd" aria-label="Collapse dataset overview">Hide ▴</button>
    </div>
    <div class="ov-gtd-grid">
      <!-- Card 1: Participating Devices -->
      <section class="ov-gtd-card" aria-label="Participating devices">
        <h3 class="ov-gtd-card-title">Participating Devices</h3>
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
                  <button type="button" class="ov-edit-alias-btn" data-ov-edit-alias="${esc(devId)}" title="Edit device alias" aria-label="Edit alias for ${esc(title)}">
                    ${editPencilSvg}
                  </button>
                </div>
                <div class="ov-gtd-meta">${metaParts.length ? esc(metaParts.join(" · ")) : "No hardware details recorded"}</div>
              </div>
            `;
          }).join("") : `<div class="ov-gtd-empty">No devices registered in this dataset.</div>`}
        </div>
      </section>

      <!-- Card 2: OS & Platform -->
      <section class="ov-gtd-card" aria-label="OS and platform">
        <h3 class="ov-gtd-card-title">OS &amp; Platform</h3>
        <div class="ov-gtd-card-body">
          ${osRows.length ? osRows.map((o) => `
            <div class="ov-gtd-kv-item">
              <div class="ov-gtd-row-top">
                <span class="ov-gtd-name">${esc(o.platform)}${o.osVersion ? ` ${esc(o.osVersion)}` : ""}</span>
                <span class="ov-pill is-slate">${o.deviceCount} ${o.deviceCount === 1 ? "dev" : "devs"}</span>
              </div>
              <div class="ov-gtd-meta">${o.build ? `Build ${esc(o.build)}` : "Build identifier unavailable"}</div>
            </div>
          `).join("") : `<div class="ov-gtd-empty">Platform details pending device capture.</div>`}
          <div class="ov-gtd-divider"></div>
          <div class="ov-gtd-kv-line">
            <span class="ov-gtd-label" title="Each epoch starts after a device reset or clock change so timestamps never mix across wipes.">Active clock epochs</span>
            <span class="ov-pill is-accent" title="Each epoch starts after a device reset or clock change so timestamps never mix across wipes.">${activeEpochs}</span>
          </div>
          <div class="ov-gtd-kv-line">
            <span class="ov-gtd-label">Display timezone</span>
            <span class="ov-gtd-mono">${esc(timezone)}</span>
          </div>
        </div>
      </section>

      <!-- Card 3: Application Inventory -->
      <section class="ov-gtd-card" aria-label="Application inventory">
        <h3 class="ov-gtd-card-title">Application Inventory</h3>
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

      <!-- Card 4: Acquisition & Session Metadata -->
      <section class="ov-gtd-card" aria-label="Acquisition and session metadata">
        <h3 class="ov-gtd-card-title">Acquisition &amp; Session</h3>
        <div class="ov-gtd-card-body">
          <div class="ov-gtd-row-top">
            <span class="ov-gtd-name" title="${esc(activeSession?.name || activeSession?.id || "All Sessions")}">${esc(activeSession?.name || activeSession?.id || "All Recorded Sessions")}</span>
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
            <span class="ov-gtd-label">Entries / Evidence</span>
            <span class="ov-gtd-mono"><strong>${entryList.length}</strong> entries · <strong>${evidenceCount}</strong> artefacts</span>
          </div>
        </div>
      </section>
    </div>
  `;
}

/**
 * Render the View & Settings popover contents.
 */
export function renderSettingsPopover({
  esc = defaultEsc,
  popoverEl,
  prefs = {},
  columns = [],
  timezone = "UTC",
  timezones = [],
  tzList = [],
} = {}) {
  if (!popoverEl) return;

  const theme = prefs?.theme || "auto";
  const density = prefs?.density || "detailed";
  const hoverPreview = Boolean(prefs?.hover_preview);
  const showAudit = Boolean(prefs?.show_system_audit);
  const showRetracted = Boolean(prefs?.show_retracted);
  const hiddenCols = prefs?.hidden_columns;

  const tzOptionsRaw = asArray(tzList).length ? tzList : timezones;
  const tzOptions = buildOptionList(tzOptionsRaw.length ? tzOptionsRaw : ["UTC", "Europe/London", "America/New_York", "America/Los_Angeles"]);

  popoverEl.innerHTML = `
    <div class="ov-settings-head">
      <strong>View &amp; Settings</strong>
      <button type="button" class="ov-btn ov-btn-ghost ov-btn-xs" data-ov-close-settings="1" aria-label="Close settings">×</button>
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
      <div class="ov-settings-title">Row Density</div>
      <div class="ov-seg ov-seg-full" role="group" aria-label="Row density">
        ${[
          { id: "compact", label: "Compact" },
          { id: "detailed", label: "Detailed" },
          { id: "technical", label: "Technical" },
        ].map((d) => `
          <button type="button" class="ov-seg-btn" data-ov-set-density="${d.id}" aria-pressed="${density === d.id ? "true" : "false"}">${d.label}</button>
        `).join("")}
      </div>
    </div>

    <div class="ov-settings-sec">
      <label class="ov-settings-title" for="ov-set-tz">Display Timezone</label>
      <select class="ov-select ov-select-full" id="ov-set-tz">
        ${tzOptions.map((opt) => `
          <option value="${esc(opt.value)}"${opt.value === timezone ? " selected" : ""}>${esc(opt.label)}</option>
        `).join("")}
      </select>
    </div>

    <div class="ov-settings-sec">
      <div class="ov-settings-title">Display Options</div>
      <label class="ov-check-row"><input type="checkbox" id="ov-set-hover"${hoverPreview ? " checked" : ""}> Hover-to-View Screenshots</label>
      <label class="ov-check-row"><input type="checkbox" id="ov-set-audit"${showAudit ? " checked" : ""}> Show System Audit</label>
      <label class="ov-check-row"><input type="checkbox" id="ov-set-retracted"${showRetracted ? " checked" : ""}> Show Retracted Entries</label>
    </div>

    <div class="ov-settings-sec">
      <div class="ov-settings-title">Visible Columns</div>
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
 * Render the slim single bottom status bar.
 */
export function renderStatusBar({
  esc = defaultEsc,
  el,
  entries = [],
  total = 0,
  filteredTotal,
  selectedCount = 0,
  sortMode = "utc",
  recordScope = "practitioner",
  tz = "UTC",
  clockCount = 0,
  showAudit = false,
} = {}) {
  if (!el) return;

  const shown = Array.isArray(entries) ? entries.length : Number(entries || 0);
  const grandTotal = Number(total || shown || 0);
  const filtTotal = filteredTotal !== undefined && filteredTotal !== null ? Number(filteredTotal) : grandTotal;
  const orderLabel = String(sortMode || "").toLowerCase() === "causal" ? "Causal order" : "Physical UTC";
  const rawScope = String(recordScope || "all").trim().toLowerCase().replace(/\s+/g, "_");
  const scopeLabelMap = {
    effective_only: "Latest revisions",
    all_revisions: "All revisions",
    include_revisions: "All revisions",
    revisions: "All revisions",
    practitioner: "Practitioner review",
    all: "All records",
    audit: "Audit trail",
    system_audit: "System audit",
  };
  const scopeText = scopeLabelMap[rawScope] || String(recordScope || "All records").replace(/_/g, " ");
  const selN = Number(selectedCount || 0);
  const clockN = Number(clockCount || 0);

  el.innerHTML = `
    <div class="ov-status-left">
      <span class="ov-status-metric"><strong>${shown}</strong>${filtTotal !== shown ? ` / ${filtTotal}` : ""} of ${grandTotal} entries</span>
      <span class="ov-status-sep" aria-hidden="true">·</span>
      <span>${esc(orderLabel)}</span>
      <span class="ov-status-sep" aria-hidden="true">·</span>
      <span>Scope: ${esc(scopeText)}</span>
      <span class="ov-status-sep" aria-hidden="true">·</span>
      <span>${esc(tz)}</span>
      ${showAudit ? `<span class="ov-status-sep" aria-hidden="true">·</span><span class="ov-status-flag">Audit visible</span>` : ""}
      ${clockN > 0 ? `<span class="ov-status-sep" aria-hidden="true">·</span><span class="ov-status-warn">⚠ ${clockN} clock skew</span>` : ""}
      ${selN > 0 ? `<span class="ov-status-sep" aria-hidden="true">·</span><span class="ov-status-accent">Selected: <strong>${selN}</strong></span>` : ""}
    </div>
    <div class="ov-status-right">
      <span class="ov-status-hint">Keys: <kbd class="ov-kbd">j</kbd>/<kbd class="ov-kbd">k</kbd> step · <kbd class="ov-kbd">Space</kbd> select · <kbd class="ov-kbd">\\</kbd> inspector · <kbd class="ov-kbd">Ctrl+K</kbd> palette</span>
    </div>
  `;
}
