/**
 * PUMA Canvas × OpenVAL Journal — Sessions & Runs Tree Pane (B3-Tree)
 * Pure ESM view module; zero side effects on import.
 */

const EDIT_ICON_SVG = `<svg width="12" height="12" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M11.5 2.5a1.77 1.77 0 0 1 2.5 2.5L5.2 13.8 2 14.5l.7-3.2L11.5 2.5z"/></svg>`;
const DUP_ICON_SVG = `<svg width="12" height="12" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="5.5" y="5.5" width="8" height="8" rx="1.5"/><path d="M10.5 5.5V3.5a1 1 0 0 0-1-1h-6a1 1 0 0 0-1 1v6a1 1 0 0 0 1 1h2"/></svg>`;
const LOGS_ICON_SVG = `<svg width="12" height="12" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 3.5h10M3 7h7M3 10.5h9M3 13.5h5"/></svg>`;

function fallbackEsc(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function defaultPurposeMeta(purpose) {
  const key = String(purpose || "actions_exploratory");
  if (key === "ground_truth_validation") {
    return { value: key, label: "Validation", desc: "Reference validation set", tone: "good" };
  }
  if (key === "rehearsal") {
    return { value: key, label: "Rehearsal", desc: "Dry-run rehearsal session", tone: "warn" };
  }
  if (key === "synthetic_demo") {
    return { value: key, label: "Demo", desc: "Example demonstration data", tone: "violet" };
  }
  return { value: key, label: "Actions", desc: "Exploratory actions capture", tone: "accent" };
}

function isManualEntry(entry) {
  if (!entry || typeof entry !== "object") return false;
  if (entry.entry_kind === "manual_activity") return true;
  const origin = String(entry.effective_origin_class || entry.origin_class || "").toLowerCase();
  if (origin === "manual_observation") return true;
  return String(entry.run_outcome || "").toLowerCase() === "manual";
}

function safeColour(raw) {
  const s = String(raw || "").trim();
  if (/^#[0-9a-fA-F]{3,8}$/.test(s)) return s;
  if (/^(?:rgb|hsl)a?\(\s*[0-9.,%\s/+-]+\)$/i.test(s)) return s;
  if (/^var\(--[a-zA-Z0-9_-]+\)$/.test(s)) return s;
  if (/^[a-zA-Z]{3,20}$/.test(s)) return s;
  return "#79b8ff";
}

function formatOsLabel(device) {
  const explicit = String(device?.os_label || device?.os_version || device?.os || "").trim();
  if (explicit) {
    if (/^\d+(?:\.\d+)*$/.test(explicit)) return `Android ${explicit}`;
    return explicit;
  }
  const androidVer = String(device?.android_version || device?.platform_version || "").trim();
  if (androidVer) {
    return /^android\b/i.test(androidVer) ? androidVer : `Android ${androidVer}`;
  }
  const iosVer = String(device?.ios_version || "").trim();
  if (iosVer) {
    return /^ios\b/i.test(iosVer) ? iosVer : `iOS ${iosVer}`;
  }
  return "";
}

const IP_PORT_RE = /^\d{1,3}(?:\.\d{1,3}){3}:\d+$/;

const RUN_STATUS_LABELS = Object.freeze({
  completed: "Completed",
  passed: "Passed",
  failed: "Failed",
  partial: "Partial",
  running: "Running",
  cancelled: "Cancelled",
  canceled: "Cancelled",
  skipped: "Skipped",
  stopped: "Stopped",
});

function formatRunStatus(status) {
  const raw = String(status || "").trim();
  if (!raw) return "";
  const key = raw.toLowerCase();
  if (Object.prototype.hasOwnProperty.call(RUN_STATUS_LABELS, key)) {
    return RUN_STATUS_LABELS[key];
  }
  return raw
    .replace(/[_-]+/g, " ")
    .replace(/\b\w/g, (ch) => ch.toUpperCase());
}

function formatDeviceSubtitle(device) {
  const parts = [];
  const model = String(device?.model || device?.device_model || "").trim();
  const os = formatOsLabel(device);
  const serial = String(device?.serial || "").trim();
  const transport = String(device?.transport || device?.connection_type || "").trim();
  const isEndpoint = IP_PORT_RE.test(serial);

  if (model) parts.push(model);
  if (os) parts.push(os);
  if (isEndpoint) {
    parts.push(`Endpoint ${serial}`);
    if (transport) parts.push(transport);
  } else if (!parts.length) {
    if (transport) parts.push(transport);
    else if (serial) parts.push(`SN ${serial}`);
  }
  return parts.join(" · ");
}

function runStatusTone(status) {
  const st = String(status || "").trim().toLowerCase();
  if (st === "failed" || st === "error") return "bad";
  if (st === "partial" || st === "uncertain") return "warn";
  if (st === "passed" || st === "completed" || st === "returned") return "good";
  if (st === "running" || st === "active") return "accent";
  return "slate";
}

function shortDisambiguator(device) {
  const id = String(device?.serial || device?.id || "").trim();
  if (!id) return "";
  return id.length > 6 ? id.slice(-4) : id;
}

/**
 * Renders the collapsible Runs, recording sessions, and phones tree pane.
 * Updates `el.innerHTML` when `el` is supplied and always returns the HTML string.
 */
export function renderSessionTree({
  esc,
  el,
  sessions = [],
  runs = [],
  devices = [],
  entries = [],
  filters = {},
  selectedDeviceIds = null,
  selectedCount = 0,
  editingDeviceId = null,
  devColorFor,
  purposeMeta,
  effSessionId,
} = {}) {
  const e = typeof esc === "function" ? esc : fallbackEsc;
  const resolvePurpose = typeof purposeMeta === "function" ? purposeMeta : defaultPurposeMeta;
  const resolveColor = typeof devColorFor === "function" ? devColorFor : () => "#79b8ff";
  const getSessionId = typeof effSessionId === "function"
    ? effSessionId
    : (entry) => String(entry?.effective_session_id ?? entry?.session_id ?? "");

  const sessionList = Array.isArray(sessions) ? sessions : [];
  const runList = Array.isArray(runs) ? runs : [];
  const deviceList = Array.isArray(devices) ? devices : [];
  const entryList = Array.isArray(entries) ? entries : [];
  const f = filters && typeof filters === "object" ? filters : {};
  const countSelected = Math.max(0, Number(selectedCount) || 0);

  const runById = new Map();
  for (const r of runList) {
    if (r && r.id != null) runById.set(String(r.id), r);
  }

  // Index entry counts & manual observation counts per session / run / device.
  const sessionEntryCounts = new Map();
  const sessionManualCounts = new Map();
  const sessionInferredRuns = new Map();
  const deviceEntryCounts = new Map();
  const runEntryCounts = new Map();

  for (const entry of entryList) {
    const sid = String(getSessionId(entry) || "");
    const rid = String(entry?.scenario_run_id || "");
    const did = String(entry?.device_id || "");
    if (sid) {
      sessionEntryCounts.set(sid, (sessionEntryCounts.get(sid) || 0) + 1);
      if (isManualEntry(entry)) {
        sessionManualCounts.set(sid, (sessionManualCounts.get(sid) || 0) + 1);
      }
      if (rid) {
        if (!sessionInferredRuns.has(sid)) sessionInferredRuns.set(sid, new Set());
        sessionInferredRuns.get(sid).add(rid);
      }
    }
    if (rid) runEntryCounts.set(rid, (runEntryCounts.get(rid) || 0) + 1);
    if (did) deviceEntryCounts.set(did, (deviceEntryCounts.get(did) || 0) + 1);
  }

  // Determine which scenario runs are linked to named sessions.
  const linkedRunIds = new Set();
  const sessionChildRuns = new Map();

  for (const sess of sessionList) {
    const sid = String(sess?.id ?? "");
    const childIds = [];
    const seen = new Set();
    const pushRun = (rid) => {
      const key = String(rid || "");
      if (!key || seen.has(key)) return;
      seen.add(key);
      childIds.push(key);
      linkedRunIds.add(key);
    };

    if (Array.isArray(sess?.run_ids)) {
      for (const rid of sess.run_ids) pushRun(rid);
    }
    for (const r of runList) {
      if (r && r.id != null && String(r.session_id || "") === sid) {
        pushRun(r.id);
      }
    }
    const inferred = sessionInferredRuns.get(sid);
    if (inferred) {
      for (const rid of inferred) pushRun(rid);
    }

    sessionChildRuns.set(
      sid,
      childIds.map((rid) => runById.get(rid) || { id: rid, scenario_name: rid }),
    );
  }

  const unboundRuns = runList.filter((r) => r && r.id != null && !linkedRunIds.has(String(r.id)));

  // Check duplicate device aliases so we only disambiguate when two devices collide.
  const aliasFreq = new Map();
  for (const d of deviceList) {
    const key = String(d?.display_label || d?.alias || d?.label || "").trim().toLowerCase();
    if (key) aliasFreq.set(key, (aliasFreq.get(key) || 0) + 1);
  }

  const activeDevSet = new Set();
  if (selectedDeviceIds instanceof Set) {
    for (const id of selectedDeviceIds) {
      const s = String(id ?? "").trim();
      if (s) activeDevSet.add(s);
    }
  } else if (Array.isArray(selectedDeviceIds)) {
    for (const id of selectedDeviceIds) {
      const s = String(id ?? "").trim();
      if (s) activeDevSet.add(s);
    }
  } else if (f.device_id != null && String(f.device_id).trim() !== "") {
    activeDevSet.add(String(f.device_id).trim());
  }

  const isAllActive = !f.session_id && !f.scenario_run_id && activeDevSet.size === 0;
  const totalCount = entryList.length;

  const sessionsHtml = sessionList.length
    ? sessionList.map((sess) => {
      const sid = String(sess?.id ?? "");
      const name = String(sess?.name || sid || "Unnamed session");
      const pm = resolvePurpose(sess?.dataset_purpose) || defaultPurposeMeta(sess?.dataset_purpose);
      const isRecording = String(sess?.status || "").toLowerCase() === "recording";
      const isActive = String(f.session_id || "") === sid && !f.scenario_run_id;
      const entryCount = Number.isFinite(Number(sess?.entry_count))
        ? Number(sess.entry_count)
        : (sessionEntryCounts.get(sid) || 0);
      const manualCount = Number.isFinite(Number(sess?.manual_count))
        ? Number(sess.manual_count)
        : (sessionManualCounts.get(sid) || 0);
      const childRuns = sessionChildRuns.get(sid) || [];

      const childRunsHtml = childRuns.map((run) => {
        const rid = String(run?.id ?? "");
        const rName = String(run?.scenario_name || run?.name || rid);
        const rActive = String(f.scenario_run_id || "") === rid;
        const st = String(run?.status || run?.state || "").trim().toLowerCase();
        const stLabel = formatRunStatus(st);
        const liveRunCount = runEntryCounts.get(rid) || 0;
        const rCount = liveRunCount > 0 ? liveRunCount : Number(run?.entry_count || run?.step_count || run?.node_count || 0);
        return `
          <div class="ov-tree-run-row${rActive ? " is-active" : ""}" style="display:flex;align-items:center;gap:2px;min-width:0;font-family:var(--ov-font-sans);">
            <button type="button" class="ov-tree-node is-nested${rActive ? " is-active" : ""}" style="flex:1 1 auto;min-width:0;font-family:var(--ov-font-sans);" data-ov-filter-run="${e(rid)}" aria-pressed="${rActive ? "true" : "false"}">
              <span class="ov-tree-branch" aria-hidden="true">↳</span>
              <span class="ov-tree-label" title="${e(rName)}">${e(rName)}</span>
              ${stLabel ? `<span class="ov-pill is-${e(runStatusTone(st))}">${e(stLabel)}</span>` : ""}
              ${rCount !== "" ? `<span class="ov-tree-count">${e(rCount)}</span>` : ""}
            </button>
            <button type="button" class="ov-btn ov-btn-ghost ov-btn-xs ov-tree-run-act" style="display:inline-flex;align-items:center;justify-content:center;width:22px;height:22px;padding:0;flex:0 0 22px;font-family:var(--ov-font-sans);" data-ov-dup-run="${e(rid)}" title="Duplicate to Build" aria-label="Duplicate ${e(rName)} to Build">${DUP_ICON_SVG}</button>
            <button type="button" class="ov-btn ov-btn-ghost ov-btn-xs ov-tree-run-act" style="display:inline-flex;align-items:center;justify-content:center;width:22px;height:22px;padding:0;flex:0 0 22px;font-family:var(--ov-font-sans);" data-ov-run-logs="${e(rid)}" title="Runner logs" aria-label="View runner logs for ${e(rName)}">${LOGS_ICON_SVG}</button>
          </div>
        `;
      }).join("");

      return `
        <div class="ov-tree-session-card${isActive ? " is-active" : ""}${isRecording ? " is-recording" : ""}">
          <button type="button" class="ov-tree-node ov-tree-session-head${isActive ? " is-active" : ""}" data-ov-filter-session="${e(sid)}" aria-pressed="${isActive ? "true" : "false"}">
            <span class="${isRecording ? "ov-live-dot" : "ov-idle-dot"}" role="img" aria-label="${isRecording ? "Recording live" : "Closed session"}" title="${isRecording ? "Recording live" : "Session recorded"}"></span>
            <span class="ov-tree-label" title="${e(name)}">${e(name)}</span>
            <span class="ov-tree-count" title="${e(entryCount)} ${entryCount === 1 ? "entry" : "entries"}">${e(entryCount)}</span>
          </button>
          <div class="ov-tree-session-meta">
            <span class="ov-pill is-${e(pm.tone || "accent")}" title="${e(pm.desc || pm.label)}">${e(pm.label)}</span>
            ${manualCount > 0 ? `<span class="ov-pill is-violet" title="${e(manualCount)} manual ${manualCount === 1 ? "observation" : "observations"}">${e(manualCount)} manual</span>` : ""}
            <button type="button" class="ov-btn ov-btn-ghost ov-btn-xs ov-tree-gtd-btn" data-ov-gtd-session="${e(sid)}" title="Recording session details" aria-label="Recording session details for ${e(name)}">Info</button>
          </div>
          ${childRunsHtml ? `<div class="ov-tree-session-runs">${childRunsHtml}</div>` : ""}
        </div>
      `;
    }).join("")
    : `<div class="ov-tree-empty">No recording sessions yet. Start one below to organise captures.</div>`;

  const unboundRunsHtml = unboundRuns.length
    ? unboundRuns.map((run) => {
      const rid = String(run?.id ?? "");
      const rName = String(run?.scenario_name || run?.name || rid);
      const rActive = String(f.scenario_run_id || "") === rid;
      const st = String(run?.status || run?.state || "").trim().toLowerCase();
      const stLabel = formatRunStatus(st);
      const liveRunCount = runEntryCounts.get(rid) || 0;
      const rCount = liveRunCount > 0 ? liveRunCount : Number(run?.entry_count || run?.step_count || run?.node_count || 0);
      return `
        <div class="ov-tree-run-row${rActive ? " is-active" : ""}" style="display:flex;align-items:center;gap:2px;min-width:0;font-family:var(--ov-font-sans);">
          <button type="button" class="ov-tree-node${rActive ? " is-active" : ""}" style="flex:1 1 auto;min-width:0;font-family:var(--ov-font-sans);" data-ov-filter-run="${e(rid)}" aria-pressed="${rActive ? "true" : "false"}">
            <span class="ov-tree-label" title="${e(rName)}">${e(rName)}</span>
            ${stLabel ? `<span class="ov-pill is-${e(runStatusTone(st))}">${e(stLabel)}</span>` : ""}
            ${rCount !== "" ? `<span class="ov-tree-count">${e(rCount)}</span>` : ""}
          </button>
          <button type="button" class="ov-btn ov-btn-ghost ov-btn-xs ov-tree-run-act" style="display:inline-flex;align-items:center;justify-content:center;width:22px;height:22px;padding:0;flex:0 0 22px;font-family:var(--ov-font-sans);" data-ov-dup-run="${e(rid)}" title="Duplicate to Build" aria-label="Duplicate ${e(rName)} to Build">${DUP_ICON_SVG}</button>
          <button type="button" class="ov-btn ov-btn-ghost ov-btn-xs ov-tree-run-act" style="display:inline-flex;align-items:center;justify-content:center;width:22px;height:22px;padding:0;flex:0 0 22px;font-family:var(--ov-font-sans);" data-ov-run-logs="${e(rid)}" title="Runner logs" aria-label="View runner logs for ${e(rName)}">${LOGS_ICON_SVG}</button>
        </div>
      `;
    }).join("")
    : `<div class="ov-tree-empty">None</div>`;

  const devicesHtml = deviceList.length
    ? deviceList.map((d) => {
      const did = String(d?.id ?? "");
      const rawAlias = String(d?.display_label || d?.alias || d?.label || "").trim();
      const aliasKey = rawAlias.toLowerCase();
      const needsDisambig = aliasKey && (aliasFreq.get(aliasKey) || 0) > 1;
      const disambig = needsDisambig ? shortDisambiguator(d) : "";
      const displayName = rawAlias || String(d?.model || did || "Unknown phone");
      const subtitle = formatDeviceSubtitle(d);
      const dotColor = safeColour(resolveColor(did));
      const isEditing = editingDeviceId != null && String(editingDeviceId) === did;
      const isActive = activeDevSet.has(did);
      const devCount = Number.isFinite(Number(d?.entry_count))
        ? Number(d.entry_count)
        : (deviceEntryCounts.get(did) || 0);

      if (isEditing) {
        return `
          <div class="ov-tree-device-row is-editing" data-ov-device-row="${e(did)}">
            <div class="ov-tree-device-editing-head">
              <span class="ov-dev-dot" style="background:${e(dotColor)};" aria-hidden="true"></span>
              <span class="ov-tree-device-sub">${e(subtitle || did)}</span>
            </div>
            <form class="ov-alias-inline-form" data-ov-alias-form="${e(did)}">
              <input type="text" class="ov-input ov-input-xs" name="alias" value="${e(d?.alias || d?.label || "")}" maxlength="80" aria-label="Phone alias" title="Press Escape or Cancel to discard" required>
              <div class="ov-alias-inline-actions">
                <button type="submit" class="ov-btn ov-btn-primary ov-btn-xs">Save</button>
                <button type="button" class="ov-btn ov-btn-ghost ov-btn-xs" data-ov-action="cancel-alias-edit">Cancel</button>
              </div>
            </form>
          </div>
        `;
      }

      return `
        <div class="ov-tree-device-row${isActive ? " is-active" : ""}" data-ov-device-row="${e(did)}">
          <button type="button" class="ov-tree-node ov-tree-device-btn${isActive ? " is-active" : ""}" data-ov-filter-device="${e(did)}" aria-pressed="${isActive ? "true" : "false"}" title="Click to toggle filter for ${e(displayName)}">
            <span class="ov-tree-chk" aria-hidden="true">${isActive ? "✓" : ""}</span>
            <span class="ov-dev-dot" style="background:${e(dotColor)};" aria-hidden="true"></span>
            <span class="ov-tree-device-text">
              <span class="ov-tree-label" title="${e(displayName)}">${e(displayName)}${disambig ? ` <span class="ov-tree-disambig">(${e(disambig)})</span>` : ""}</span>
              ${subtitle ? `<span class="ov-tree-device-sub" title="${e(subtitle)}">${e(subtitle)}</span>` : ""}
            </span>
            ${devCount > 0 ? `<span class="ov-tree-count">${e(devCount)}</span>` : ""}
          </button>
          <button type="button" class="ov-btn ov-btn-ghost ov-btn-xs ov-alias-edit-btn" data-ov-edit-alias="${e(did)}" title="Rename phone alias" aria-label="Rename phone alias for ${e(displayName)}">${EDIT_ICON_SVG}</button>
        </div>
      `;
    }).join("")
    : `<div class="ov-tree-empty">No phones recorded yet.</div>`;

  const html = `
    <div class="ov-pane-head">
      <span class="ov-pane-title">Runs &amp; sessions</span>
      <button type="button" class="ov-btn ov-btn-ghost ov-btn-xs" data-ov-action="toggle-tree" title="Collapse sessions pane" aria-label="Collapse sessions pane">×</button>
    </div>
    <div class="ov-tree-scroll" role="navigation" aria-label="Recording sessions, standalone runs, and phones">
      <button type="button" class="ov-tree-node ov-tree-root${isAllActive ? " is-active" : ""}" data-ov-tree-all="1" aria-pressed="${isAllActive ? "true" : "false"}">
        <span class="ov-tree-label">All entries</span>
        <span class="ov-tree-count">${e(totalCount)}</span>
      </button>

      <div class="ov-tree-sec-label">Recording sessions</div>
      <div class="ov-tree-sec-group">${sessionsHtml}</div>

      <div class="ov-tree-sec-label" title="Runs not added to a recording session">Standalone runs</div>
      <div class="ov-tree-sec-group">${unboundRunsHtml}</div>

      <div class="ov-tree-sec-label" title="Click one or more phones to filter">Phones</div>
      <div class="ov-tree-sec-group">${devicesHtml}</div>
    </div>
    <div class="ov-tree-footer">
      <div class="ov-tree-footer-row">
        <button type="button" class="ov-btn ov-btn-sm" data-ov-action="start-session" title="Start a new recording session">+ Session</button>
        <button type="button" class="ov-btn ov-btn-sm" data-ov-action="open-bind" title="Add selected entries to a recording session"${countSelected > 0 ? "" : " disabled"}>Assign (${e(countSelected)})</button>
      </div>
    </div>
  `;

  if (el && "innerHTML" in el) {
    el.innerHTML = html;
  }
  return html;
}
