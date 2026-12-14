import { icon } from "./icons.js";
import {
  state, esc, safe, num, localTime, utcStamp, formatBytes,
  statusStamp, actionBtn, windowPanel, dataTable, dlGrid, alertRow,
  openDialog, api,
} from "./components.js";

function kpiTile(label, value, unit, actionName, actionVal = "") {
  return `<button type="button" class="pf-kpi" data-action="${esc(actionName)}" data-value="${esc(actionVal)}">` +
    `<span>${esc(label)}</span><strong>${num(value)} <small>${esc(unit)}</small></strong></button>`;
}

export function overviewView() {
  const ov = state.overview;
  if (!ov) return windowPanel("Overview", `<p class="pf-empty">Loading operational summary…</p>`);
  const c = ov.counts;
  const isPreview = Boolean(state.config?.preview);

  const kpis = `<div class="pf-kpi-strip">` +
    kpiTile("Connected devices", c.connected_devices, `of ${num(c.total_devices)} assets`, "go-devices-filter", "device") +
    kpiTile("Needs preparation", c.devices_needing_prep, "devices", "go-devices-filter", "prep") +
    kpiTile("Active / queued runs", c.active_or_queued_jobs, "jobs", "go-runs", "") +
    kpiTile("Runs needing review", c.runs_needing_review, "runs", "go-runs-review", "") +
    kpiTile("App version changes", c.version_changes, "packages", "go-devices-filter", "all") +
    kpiTile("Evidence issues", c.evidence_issues, "artifacts", "go-devices-filter", "all") +
    `</div>`;

  const alertsHtml = ov.alerts.length
    ? ov.alerts.map(alertRow).join("")
    : `<p class="pf-empty">No unresolved identity conflicts, failed jobs, version drift alerts, or missing evidence.</p>`;

  const devRows = ov.actionable_devices.map((d) => [
    `<button type="button" class="pf-btn pf-btn-sm" data-action="open-device" data-value="${esc(d.id)}">${esc(d.asset_tag || d.id.slice(0, 8))}</button>`,
    `<strong>${esc(d.alias)}</strong><div><small>${safe(d.model)} · ${safe(d.transport)}</small></div>`,
    safe(d.android ? `Android ${d.android}` : d.os_version),
    statusStamp(d.state),
    d.pending_reviews ? statusStamp("review_required", `${d.pending_reviews} review`) : statusStamp("ready", "Clear"),
    localTime(d.last_activity_at),
  ]);

  const jobRows = ov.active_jobs.map((j) => [
    `<strong>${esc(j.payload.name)}</strong><div><small>${safe(j.payload.device)} · r${num(j.payload.template_revision)}</small></div>`,
    statusStamp(j.state),
    localTime(j.started || j.created),
    actionBtn("Open runs", "go-runs", "", "pf-btn-sm"),
  ]);

  const revRows = ov.runs_needing_review.map((r) => [
    `<strong>${safe(r.app_name)}</strong><div><small>${safe(r.run_label)} · ${num(r.counts.PASS)}P/${num(r.counts.FAIL)}F</small></div>`,
    r.asset ? esc(r.asset.label) : `<span class="pf-muted">Unlinked</span>`,
    statusStamp(r.observation_state || "not_checked"),
    actionBtn("Review", "open-run", r.id, "pf-btn-sm pf-btn-primary"),
  ]);

  const actRows = ov.recent_events.map((ev) => [
    localTime(ev.occurred_at),
    esc(ev.device_alias || ev.device_id.slice(0, 8)),
    esc(ev.source),
    esc(ev.summary),
  ]);

  const headerActions =
    actionBtn("Register device", "open-register-device", "", "pf-btn-primary") +
    actionBtn("Discover", "discover", "", isPreview ? "" : "", isPreview ? "disabled title='Disabled in preview mode'" : "") +
    actionBtn("Run template", "go-runs", "");

  return `
    <div class="pf-page-head">
      <div>
        <h1>Overview</h1>
        <p>Operational control surface — devices, preparation blockers, active runs, and recent biographical changes.</p>
      </div>
      <div class="pf-actions">${headerActions}</div>
    </div>
    ${kpis}
    <div class="pf-grid">
      <div>
        ${windowPanel("Actionable Andon alerts", alertsHtml, actionBtn("Refresh", "refresh-overview", "", "pf-btn-sm"))}
        ${windowPanel("Actionable devices", dataTable(["Asset", "Device", "OS", "Connection", "Attention", "Last activity"], devRows, "No devices registered yet. Register or discover a device."), actionBtn("All devices", "go-devices-filter", "all", "pf-btn-sm"))}
        ${windowPanel("Recent biographical activity", dataTable(["Occurred", "Device", "Source", "Summary"], actRows, "No device events recorded yet."))}
      </div>
      <div>
        ${windowPanel("Appium & bench readiness",
          `<p>Endpoint: <code>${esc(state.config?.appium_url || "")}</code></p>` +
          `<div class="pf-actions">${statusStamp(!ov.appium ? "unknown" : ov.appium.ready ? "ready" : "offline", !ov.appium ? "Unchecked" : ov.appium.ready ? "Appium ready" : "Appium offline")} ` +
          actionBtn("Check Appium", "appium", "", "pf-btn-sm") + `</div>` +
          `<p class="pf-muted">Refreshed ${localTime(ov.refreshed_at)}</p>`)}
        ${windowPanel("Active & queued jobs", dataTable(["Run", "State", "Time", ""], jobRows, "No queued or active jobs."), actionBtn("All runs", "go-runs", "", "pf-btn-sm"))}
        ${windowPanel("Runs requiring review", dataTable(["Run", "Device", "Observation", ""], revRows, "No runs pending review."), actionBtn("Runs & review", "go-runs-review", "", "pf-btn-sm"))}
      </div>
    </div>
  `;
}

export function devicesView() {
  const f = state.deviceFilter;
  const q = f.q.trim().toLowerCase();
  const filtered = state.devices.filter((d) => {
    if (f.status === "device" && d.state !== "device") return false;
    if (f.status === "offline" && d.state === "device") return false;
    if (f.status === "prep" && d.pending_reviews === 0 && d.state === "device") return false;
    if (!q) return true;
    return [d.id, d.asset_tag, d.alias, d.model, d.manufacturer, d.serial, d.primary_account]
      .some((v) => String(v || "").toLowerCase().includes(q));
  });

  const pageSize = 20;
  const totalPages = Math.max(1, Math.ceil(filtered.length / pageSize));
  const curPage = Math.min(f.page, totalPages - 1);
  const pageItems = filtered.slice(curPage * pageSize, (curPage + 1) * pageSize);

  const devRows = pageItems.map((d) => [
    `<button type="button" class="pf-btn pf-btn-sm" data-action="select-device" data-value="${esc(d.id)}">${esc(d.asset_tag || d.id.slice(0, 8))}</button>`,
    `<strong>${esc(d.alias)}</strong><div><small>${safe(d.model)} · ${safe(d.transport)}</small></div>`,
    safe(d.android ? `Android ${d.android}` : d.os_version),
    statusStamp(d.state),
    d.pending_reviews ? statusStamp("review_required", `${d.pending_reviews} pending`) : statusStamp("ready", "Ready/Clear"),
    `L${num(d.active_epoch_number || 1)}`,
    localTime(d.last_activity_at),
  ]);
  const rowAttrs = pageItems.map((d) =>
    `data-device-row="${esc(d.id)}"${d.id === state.deviceId ? ' aria-selected="true"' : ""}`
  );

  const pager = totalPages > 1
    ? `<div class="pf-actions"><span>Page ${curPage + 1} of ${totalPages} (${num(filtered.length)} devices)</span>` +
      actionBtn("Prev", "dev-page", String(Math.max(0, curPage - 1)), "pf-btn-sm", curPage === 0 ? "disabled" : "") +
      actionBtn("Next", "dev-page", String(Math.min(totalPages - 1, curPage + 1)), "pf-btn-sm", curPage >= totalPages - 1 ? "disabled" : "") +
      `</div>`
    : `<span>${num(filtered.length)} of ${num(state.devices.length)} devices</span>`;

  const reconciliationsHtml = state.reconciliations.length
    ? state.reconciliations.map((rec) =>
      `<div class="pf-alert pf-alert-error"><div><strong>Pending identity reconciliation: ${esc(rec.candidate_model)} (${esc(rec.candidate_serial)})</strong>` +
      `<div><small>${esc(rec.candidate_transport)} · Detected ${localTime(rec.created_at)}</small></div></div>` +
      actionBtn("Resolve identity", "open-reconcile", rec.id, "pf-btn-sm pf-btn-primary") + `</div>`
    ).join("")
    : "";

  const ws = state.workspace;
  const isPreview = Boolean(state.config?.preview);

  return `
    <div class="pf-page-head">
      <div>
        <h1>Devices</h1>
        <p>Persistent device assets, hardware/OS configuration, lifecycle epochs, accounts, apps, and chronological history.</p>
      </div>
      <div class="pf-actions">
        ${actionBtn("Register device", "open-register-device", "", "pf-btn-primary")}
        ${actionBtn("Discover ADB", "discover", "", "", isPreview ? "disabled title='Disabled in preview mode'" : "")}
      </div>
    </div>
    ${reconciliationsHtml}
    ${windowPanel("Registered test devices",
      `<div class="pf-toolbar">
        <label class="pf-field"><span class="pf-field-label">Search devices</span>
          <input id="dev-search" type="search" value="${esc(f.q)}" placeholder="Asset tag, label, model, account">
        </label>
        <label class="pf-field"><span class="pf-field-label">Status filter</span>
          <select id="dev-status-filter">
            <option value="all"${f.status === "all" ? " selected" : ""}>All devices</option>
            <option value="device"${f.status === "device" ? " selected" : ""}>Connected only</option>
            <option value="offline"${f.status === "offline" ? " selected" : ""}>Offline / unverified</option>
            <option value="prep"${f.status === "prep" ? " selected" : ""}>Needs preparation / offline</option>
          </select>
        </label>
      </div>` +
      dataTable(["Asset ID", "Label / Model", "OS", "Connection", "Readiness", "Epoch", "Last activity"], devRows,
        "No devices match your filters. Register a device manually or run ADB discovery.", { rowAttrs }),
      pager
    )}
    ${ws ? renderDeviceWorkspace(ws) : windowPanel("Device biography", `<p class="pf-empty">Select a device above to inspect its biography, accounts, apps, history, and evidence.</p>`)}
  `;
}

function renderDeviceWorkspace(ws) {
  const dev = ws.device;
  const activeEp = ws.epochs.find((e) => e.id === ws.selected_epoch_id) || ws.epochs[0];
  const epochOptions = ws.epochs.map((ep) =>
    `<option value="${esc(ep.id)}"${ep.id === ws.selected_epoch_id ? " selected" : ""}>` +
    `Lifecycle ${num(ep.epoch_number)}: ${esc(ep.label)}${ep.is_active ? " (Current)" : " (Historical)"}</option>`
  ).join("");

  const histBanner = ws.is_historical_epoch
    ? `<div class="pf-note"><strong>Viewing historical lifecycle period (Lifecycle ${num(activeEp?.epoch_number)}).</strong> ` +
      `Historical accounts, app versions, and configurations are preserved for reference and are NOT current device state. ` +
      actionBtn("Return to current epoch", "select-epoch", ws.active_epoch_id, "pf-btn-sm") + `</div>`
    : "";

  const ctxHeader = `
    <div class="pf-device-context">
      <div class="pf-context-top">
        <div>
          <h2>${esc(dev.asset_tag || dev.id.slice(0, 8))} — ${esc(dev.alias)}</h2>
          <div class="pf-context-meta">
            <span><strong>Model:</strong> ${safe(dev.manufacturer)} ${safe(dev.model)}</span>
            <span><strong>OS:</strong> ${safe(dev.android ? `Android ${dev.android}` : dev.os_version)} (${safe(dev.android_build)})</span>
            <span><strong>Connection:</strong> ${statusStamp(dev.state)}</span>
            <span><strong>Readiness:</strong> ${statusStamp(ws.preflight.overall)}</span>
            <span><strong>Primary account:</strong> ${safe(dev.primary_account, "Unrecorded")}</span>
          </div>
        </div>
        <div class="pf-actions">
          ${actionBtn("Log activity", "open-log-activity", dev.id, "pf-btn-primary")}
          ${actionBtn("Refresh device", "refresh-device", dev.id)}
          ${actionBtn("Run template", "run-for-device", dev.id)}
          ${actionBtn("New lifecycle / Reset", "open-new-epoch", dev.id)}
          <a class="pf-btn" href="/api/export/device/${encodeURIComponent(dev.id)}.xlsx?epoch_id=${encodeURIComponent(ws.selected_epoch_id)}">Export Excel</a>
          <a class="pf-btn" href="/api/export/device/${encodeURIComponent(dev.id)}.json?epoch_id=${encodeURIComponent(ws.selected_epoch_id)}">JSON manifest</a>
        </div>
      </div>
      <div class="pf-toolbar">
        <label class="pf-field"><span class="pf-field-label">Lifecycle period (Epoch)</span>
          <select id="device-epoch-select">${epochOptions}</select>
        </label>
        <span class="pf-muted">Stable UUID: <code>${esc(dev.id)}</code></span>
      </div>
    </div>
    ${histBanner}
  `;

  const tabs = [
    ["summary", "Summary", "devices"],
    ["accounts", "Accounts", "accounts"],
    ["apps", "Apps", "catalogue"],
    ["history", "History", "history"],
    ["evidence", "Evidence", "evidence"],
  ];
  const tabBar = `<div class="pf-tabs" role="tablist" aria-label="Device biography sections">` +
    tabs.map(([id, label, ic]) =>
      `<button type="button" role="tab" id="tab-${id}" aria-selected="${state.deviceTab === id}" ` +
      `aria-controls="panel-${id}" data-action="device-tab" data-value="${id}">${icon(ic)} ${esc(label)}</button>`
    ).join("") + `</div>`;

  let tabBody = "";
  if (state.deviceTab === "summary") tabBody = renderDeviceSummaryTab(ws);
  else if (state.deviceTab === "accounts") tabBody = renderDeviceAccountsTab(ws);
  else if (state.deviceTab === "apps") tabBody = renderDeviceAppsTab(ws);
  else if (state.deviceTab === "history") tabBody = renderDeviceHistoryTab(ws);
  else tabBody = renderDeviceEvidenceTab(ws);

  return ctxHeader + windowPanel(`${dev.alias} — ${tabs.find((t) => t[0] === state.deviceTab)?.[1] || "Summary"}`,
    `${tabBar}<div role="tabpanel" id="panel-${state.deviceTab}" aria-labelledby="tab-${state.deviceTab}">${tabBody}</div>`
  );
}

function renderDeviceSummaryTab(ws) {
  const dev = ws.device;
  const passport = dlGrid([
    ["Asset identifier", `<code>${esc(dev.asset_tag || dev.id)}</code>`],
    ["Friendly name", esc(dev.alias)],
    ["Physical / Virtual", esc(dev.transport === "Emulator" ? "Virtual (Emulator)" : (dev.form_factor || "Physical"))],
    ["Manufacturer / Model", `${safe(dev.manufacturer)} / ${safe(dev.model)}`],
    ["OS / Build / Security patch", `${safe(dev.android || dev.os_version)} / ${safe(dev.android_build)} / ${safe(dev.security_patch)}`],
    ["Connection / Transport", `${statusStamp(dev.state)} <small>${safe(dev.transport)}</small>`],
    ["Custodian / Location", `${safe(dev.profile?.custodian)} / ${safe(dev.profile?.location)}`],
    ["Purpose", safe(dev.profile?.purpose)],
    ["Last activity", localTime(dev.last_activity_at)],
    ["Last successful run", ws.last_successful_run ? actionBtn(ws.last_successful_run.app_name + " · " + ws.last_successful_run.run_label, "open-run", ws.last_successful_run.id, "pf-btn-sm") : "None recorded"],
  ]);

  const gateRows = ws.preflight.gates.map((g) => [
    esc(g.label),
    statusStamp(g.status),
    esc(g.remedy || "—"),
    g.action === "confirm_login" && g.account_id
      ? actionBtn("Confirm login", "confirm-login", g.account_id, "pf-btn-sm pf-btn-primary")
      : g.action === "discover"
        ? actionBtn("Discover", "discover", "", "pf-btn-sm")
        : "",
  ]);

  const cfgRows = ws.config_fields.map((c) => [
    `<strong>${esc(c.label)}</strong>`,
    c.observed_value ? `${esc(c.observed_value)}<div><small>Observed ${localTime(c.observed_at)}</small></div>` : `<span class="pf-muted">Unknown</span>`,
    c.manual_value ? `${esc(c.manual_value)}<div><small>${esc(c.manual_actor || "practitioner")} · ${localTime(c.manual_updated_at)}</small></div>` : `<span class="pf-muted">Not entered</span>`,
    c.conflict_state === "conflict" ? statusStamp("conflict", "Observed differs") : statusStamp("ready", "Aligned"),
  ]);

  const aliasRows = ws.aliases.map((a) => [
    `<strong>${esc(a.alias_type)}</strong><div><small>${esc(a.notes || "—")}</small></div>`,
    `<code>${esc(a.alias_value)}</code>`,
    a.confirmed ? statusStamp("confirmed", "Confirmed") : statusStamp("pending", "Unconfirmed"),
    localTime(a.last_seen),
  ]);

  return `
    <div class="pf-grid">
      <div>
        ${windowPanel("Device passport", passport, actionBtn("Edit configuration", "open-edit-config", dev.id, "pf-btn-sm pf-btn-primary"))}
        ${windowPanel("Observed vs practitioner-entered configuration",
          dataTable(["Setting", "Automatically observed", "Practitioner-entered", "State"], cfgRows, "No configuration recorded."))}
      </div>
      <div>
        ${windowPanel("Baseline readiness gates", dataTable(["Gate", "State", "Details / Action needed", ""], gateRows, "No readiness gates computed."))}
        ${windowPanel("Identifier aliases", dataTable(["Type / Notes", "Identifier", "State", "Last seen"], aliasRows, "No identifier aliases recorded."))}
      </div>
    </div>
  `;
}

function renderDeviceAccountsTab(ws) {
  const dev = ws.device;
  const acctRows = ws.accounts.map((a) => [
    `<strong>${esc(a.scope.replaceAll("_", " "))}</strong><div><small>${esc(a.platform)}</small></div>`,
    a.app_package ? `<code>${esc(a.app_package)}</code>` : "Device-level",
    `<strong>${safe(a.display_name)}</strong><div><small>${safe(a.login_identifier)}</small></div>`,
    a.vault_reference ? `<code>${esc(a.vault_reference)}</code>` : `<span class="pf-muted">None</span>`,
    statusStamp(a.status) + (a.last_confirmed_at ? `<div><small>${localTime(a.last_confirmed_at)}</small></div>` : ""),
    `<div class="pf-actions">` +
      actionBtn("Confirm login", "confirm-login", a.id, "pf-btn-sm pf-btn-primary") +
      actionBtn("Edit", "open-edit-account", a.id, "pf-btn-sm") +
      actionBtn("+ Contact", "open-add-contact", a.id, "pf-btn-sm") +
    `</div>`,
  ]);

  const relRows = [];
  for (const a of ws.accounts) {
    for (const c of (a.contacts || [])) {
      relRows.push([
        `${esc(a.display_name || a.login_identifier)}<div><small>${esc(c.app_package || "App")}</small></div>`,
        `<strong>${esc(c.exact_display_name)}</strong><div><small>${safe(c.target_identifier)}</small></div>`,
        esc(c.relationship_type),
        c.target_device_id ? actionBtn(c.target_device_id.slice(0, 10), "open-device", c.target_device_id, "pf-btn-sm") : "External / Synthetic",
        localTime(c.verified_at),
        actionBtn("Remove", "delete-contact", c.id, "pf-btn-sm pf-btn-danger"),
      ]);
    }
  }

  return `
    <div class="pf-note">Credential safety: PUMA Canvas stores vault and recovery references only. Never enter raw passwords, PINs, OTPs, or tokens.</div>
    ${windowPanel("Accounts in selected lifecycle period",
      dataTable(["Scope", "App", "Display / Login", "Vault reference", "Status / Confirmed", "Actions"], acctRows,
        "No accounts recorded for this lifecycle epoch."),
      actionBtn("Add account", "open-add-account", dev.id, "pf-btn-sm pf-btn-primary"))}
    ${windowPanel("Test contacts & cross-device relationships",
      dataTable(["Owner account", "Exact display name in app", "Role", "Target device", "Verified", ""], relRows,
        "No test recipient relationships configured for accounts in this epoch."))}
  `;
}

function renderDeviceAppsTab(ws) {
  const dev = ws.device;
  const af = state.deviceAppFilter;
  const q = af.q.trim().toLowerCase();
  const filtered = ws.apps.filter((app) => {
    if (af.kind === "puma" && !app.puma_available) return false;
    if (af.kind === "changed" && !app.change_detected_at && app.compatibility_state !== "mismatch") return false;
    if (af.kind === "Downloaded" && app.kind !== "Downloaded") return false;
    if (af.kind === "System" && app.kind !== "System") return false;
    if (!q) return true;
    return [app.app_name, app.package].some((v) => String(v || "").toLowerCase().includes(q));
  });

  const rows = filtered.map((app) => [
    `<strong>${esc(app.app_name)}</strong><div><small class="mono">${esc(app.package)}</small></div>`,
    safe(app.kind),
    `${safe(app.version_name, "Unknown")}<div><small>Build ${safe(app.version_code)}</small></div>` +
      (app.previous_version ? `<div><small>Prev ${esc(app.previous_version)} (${localTime(app.change_detected_at)})</small></div>` : ""),
    app.supported_version ? `<code>${esc(app.supported_version)}</code>` : `<span class="pf-muted">Unsupported in PUMA</span>`,
    statusStamp(app.compatibility_state),
    statusStamp(app.account_status),
    `<div class="pf-actions">` +
      actionBtn("Log manual activity", "open-log-activity-pkg", `${dev.id}|${app.package}`, "pf-btn-sm") +
      (app.puma_available ? actionBtn("Assign run", "regression", `${dev.id}/${app.puma_app_id}`, "pf-btn-sm pf-btn-primary") : "") +
    `</div>`,
  ]);

  return `
    <div class="pf-toolbar">
      <label class="pf-field"><span class="pf-field-label">Search installed apps</span>
        <input id="device-app-search" type="search" value="${esc(af.q)}" placeholder="App name or package">
      </label>
      <label class="pf-field"><span class="pf-field-label">Filter</span>
        <select id="device-app-filter">
          <option value="all"${af.kind === "all" ? " selected" : ""}>All installed apps (${num(ws.apps.length)})</option>
          <option value="puma"${af.kind === "puma" ? " selected" : ""}>PUMA supported</option>
          <option value="changed"${af.kind === "changed" ? " selected" : ""}>Version changed / mismatch</option>
          <option value="Downloaded"${af.kind === "Downloaded" ? " selected" : ""}>Downloaded</option>
          <option value="System"${af.kind === "System" ? " selected" : ""}>System</option>
        </select>
      </label>
    </div>
    ${dataTable(["Application / Package", "Type", "Observed version", "PUMA expected", "Compatibility", "Account", "Actions"], rows,
      "No applications match these filters. Connect and discover the device, or log manual app installation.")}
  `;
}

function renderDeviceHistoryTab(ws) {
  const dev = ws.device;
  const hf = state.historyFilter;
  const pageData = state.historyPage || ws.history;
  const items = pageData.items || [];
  const total = pageData.total || 0;

  const typeOpts = (state.config?.activity_types || []).map((t) =>
    `<option value="${esc(t.id)}"${hf.activity_type === t.id ? " selected" : ""}>${esc(t.label)}</option>`
  ).join("");

  const rows = items.map((ev) => [
    `<div><strong>${utcStamp(ev.occurred_at, ev.occurred_tz_offset)}</strong></div>` +
      `<div><small>Recorded ${localTime(ev.recorded_at)}</small></div>`,
    `${esc(ev.source)}<div><small>${esc(ev.actor)}</small></div>`,
    `<strong>${esc(ev.activity_label || ev.activity_type)}</strong>` +
      (ev.app_package ? `<div><small>${esc(ev.app_package)}</small></div>` : ""),
    `<div>${esc(ev.summary)}</div>` +
      (ev.expected_result ? `<div><small><strong>Expected:</strong> ${esc(ev.expected_result)}</small></div>` : "") +
      (ev.observed_result ? `<div><small><strong>Observed:</strong> ${esc(ev.observed_result)}</small></div>` : "") +
      (ev.correction_of ? `<div>${statusStamp("pending", "Correction of " + ev.correction_of.slice(0, 10))}</div>` : ""),
    `<div class="pf-actions">` +
      (ev.run_id ? actionBtn("Open run", "open-run", ev.run_id, "pf-btn-sm") : "") +
      actionBtn("Correct", "open-correct-activity", ev.id, "pf-btn-sm") +
    `</div>`,
  ]);

  const pager = total > hf.limit
    ? `<div class="pf-actions"><span>Showing ${hf.offset + 1}–${Math.min(hf.offset + hf.limit, total)} of ${num(total)} events</span>` +
      actionBtn("Prev", "hist-page", String(Math.max(0, hf.offset - hf.limit)), "pf-btn-sm", hf.offset === 0 ? "disabled" : "") +
      actionBtn("Next", "hist-page", String(hf.offset + hf.limit), "pf-btn-sm", hf.offset + hf.limit >= total ? "disabled" : "") +
      `</div>`
    : `<span>${num(total)} events in epoch</span>`;

  return `
    <div class="pf-toolbar">
      <label class="pf-field"><span class="pf-field-label">Search history</span>
        <input id="hist-search" type="search" value="${esc(hf.q)}" placeholder="Description, expected, observed, app">
      </label>
      <label class="pf-field"><span class="pf-field-label">Activity type</span>
        <select id="hist-type-filter"><option value="">All types</option>${typeOpts}</select>
      </label>
      <label class="pf-field"><span class="pf-field-label">Source</span>
        <select id="hist-source-filter">
          <option value="">All sources</option>
          <option value="manual"${hf.source === "manual" ? " selected" : ""}>Manual</option>
          <option value="discovery"${hf.source === "discovery" ? " selected" : ""}>Discovery</option>
          <option value="puma"${hf.source === "puma" ? " selected" : ""}>PUMA runner</option>
          <option value="import"${hf.source === "import" ? " selected" : ""}>Imported</option>
        </select>
      </label>
      ${actionBtn("Log manual activity", "open-log-activity", dev.id, "pf-btn-primary")}
    </div>
    ${windowPanel("Chronological device biography",
      dataTable(["Occurred / Recorded", "Source / Actor", "Activity / Context", "Details", "Actions"], rows, "No biographical events match these filters."),
      pager)}
  `;
}

function renderDeviceEvidenceTab(ws) {
  const dev = ws.device;
  const rows = ws.evidence.map((ev) => [
    `<strong>${esc(ev.filename)}</strong><div><small class="mono">${esc(ev.relative_path || ev.filename)}</small></div>`,
    esc(ev.evidence_type),
    formatBytes(ev.file_size),
    `<small class="mono">${safe(ev.sha256 ? ev.sha256.slice(0, 16) + "…" : "")}</small>`,
    statusStamp(ev.integrity_status) + (ev.last_checked_at ? `<div><small>${localTime(ev.last_checked_at)}</small></div>` : ""),
    `<div class="pf-actions">` +
      (ev.evidence_type === "Screenshot" && ev.integrity_status !== "missing"
        ? actionBtn("Preview", "preview-evidence", ev.id, "pf-btn-sm")
        : "") +
      (ev.run_id ? actionBtn("Run", "open-run", ev.run_id, "pf-btn-sm") : "") +
    `</div>`,
  ]);

  return windowPanel("Device & run evidence manifest",
    `<div id="evd-preview-box" hidden class="pf-capture-preview"></div>` +
    dataTable(["Filename / Path", "Type", "Size", "SHA-256", "Integrity", ""], rows, "No evidence artifacts linked to this device yet."),
    actionBtn("Verify all hashes", "verify-device-evidence", dev.id, "pf-btn-sm pf-btn-primary") +
    actionBtn("Attach evidence", "open-attach-evidence", dev.id, "pf-btn-sm")
  );
}

// --- Device Modals ---

export function showRegisterDeviceModal() {
  openDialog("Register test device", `
    <form id="register-device-form">
      <div class="pf-form-grid">
        <label class="pf-field"><span class="pf-field-label">Friendly device name *</span>
          <input name="alias" required maxlength="80" placeholder="Moto G32 — Lab Bench A"></label>
        <label class="pf-field"><span class="pf-field-label">Asset tag (auto-assigned if blank)</span>
          <input name="asset_tag" maxlength="70" placeholder="PF-001"></label>
        <label class="pf-field"><span class="pf-field-label">Platform *</span>
          <select name="platform"><option value="android">Android</option><option value="ios">iOS</option></select></label>
        <label class="pf-field"><span class="pf-field-label">Physical or virtual *</span>
          <select name="form_factor"><option value="physical">Physical device</option><option value="virtual">Virtual emulator / simulator</option></select></label>
        <label class="pf-field"><span class="pf-field-label">Manufacturer</span>
          <input name="manufacturer" maxlength="60" placeholder="motorola"></label>
        <label class="pf-field"><span class="pf-field-label">Model</span>
          <input name="model" maxlength="80" placeholder="Moto G32"></label>
        <label class="pf-field"><span class="pf-field-label">OS version</span>
          <input name="os_version" maxlength="40" placeholder="13"></label>
        <label class="pf-field"><span class="pf-field-label">Primary account (optional)</span>
          <input name="primary_account" maxlength="160" placeholder="farm01@example.test"></label>
        <label class="pf-field"><span class="pf-field-label">Credential vault reference (no passwords)</span>
          <input name="vault_reference" maxlength="160" placeholder="vault://lab/pf-001"></label>
        <label class="pf-field"><span class="pf-field-label">Custodian</span>
          <input name="custodian" maxlength="100" placeholder="Forensic Lab A"></label>
        <label class="pf-field"><span class="pf-field-label">Bench location</span>
          <input name="location" maxlength="100" placeholder="Bench A / Port 1"></label>
        <label class="pf-field"><span class="pf-field-label">Purpose</span>
          <input name="purpose" maxlength="160" placeholder="Browser & messaging ground truth"></label>
      </div>
      <label class="pf-field"><span class="pf-field-label">Notes</span>
        <textarea name="notes" rows="2" maxlength="1200"></textarea></label>
      <div class="pf-actions"><button type="submit" class="pf-btn pf-btn-primary">Register device</button></div>
    </form>
  `);
}

export function showLogActivityModal(deviceId, prefillPkg = "") {
  const ws = state.workspace;
  const presets = [
    ["device_prepared", "Device prepared"],
    ["account_created", "Account created"],
    ["account_login_confirmed", "Login confirmed"],
    ["app_installed", "App installed"],
    ["app_updated", "App updated"],
    ["contact_added", "Contact added"],
    ["message_sent", "Message sent"],
    ["message_received", "Message received"],
    ["call_made", "Call made"],
    ["photo_captured", "Photo captured"],
    ["file_downloaded", "File downloaded"],
    ["bookmark_created", "Bookmark created"],
    ["setting_changed", "Setting changed"],
    ["sim_changed", "SIM changed"],
    ["sd_card_changed", "SD changed"],
    ["extraction_performed", "Extraction"],
    ["device_reset", "Reset"],
  ];
  const typeOpts = (state.config?.activity_types || []).map((t) =>
    `<option value="${esc(t.id)}">${esc(t.label)}</option>`
  ).join("");
  const acctOpts = (ws?.accounts || []).map((a) =>
    `<option value="${esc(a.id)}">${esc(a.display_name || a.login_identifier)} (${esc(a.app_package || a.scope)})</option>`
  ).join("");
  const otherDevs = state.devices.filter((d) => d.id !== deviceId).map((d) =>
    `<option value="${esc(d.id)}">${esc(d.asset_tag || d.id.slice(0, 6))} — ${esc(d.alias)}</option>`
  ).join("");

  openDialog("Log manual activity", `
    <div class="pf-preset-grid" aria-label="Quick presets">
      ${presets.map(([id, lbl]) => `<button type="button" class="pf-btn pf-btn-sm" data-preset-type="${esc(id)}">${esc(lbl)}</button>`).join("")}
    </div>
    <form id="log-activity-form" data-device="${esc(deviceId)}">
      <div class="pf-form-grid">
        <label class="pf-field"><span class="pf-field-label">Activity type *</span>
          <select name="activity_type" id="act-type-select" required>${typeOpts}</select></label>
        <label class="pf-field"><span class="pf-field-label">App package / context</span>
          <input name="app_package" value="${esc(prefillPkg)}" list="app-ids" placeholder="Device-level or package"></label>
        <label class="pf-field"><span class="pf-field-label">Time occurred (ISO UTC or offset; blank = now)</span>
          <input name="occurred_at" placeholder="2026-11-24T10:30:00+00:00"></label>
      </div>
      <label class="pf-field"><span class="pf-field-label">Description / observed result *</span>
        <textarea name="summary" required rows="3" maxlength="2000" placeholder="What was performed and observed on the device"></textarea></label>
      <details>
        <summary>Optional context (actor, account, other device, expected result, attachment)</summary>
        <div class="pf-form-grid">
          <label class="pf-field"><span class="pf-field-label">Actor</span>
            <input name="actor" value="practitioner" maxlength="80"></label>
          <label class="pf-field"><span class="pf-field-label">Relevant account</span>
            <select name="account_id"><option value="">None</option>${acctOpts}</select></label>
          <label class="pf-field"><span class="pf-field-label">Other participating device</span>
            <select name="other_device_id"><option value="">None</option>${otherDevs}</select></label>
          <label class="pf-field"><span class="pf-field-label">Expected result</span>
            <input name="expected_result" maxlength="600"></label>
          <label class="pf-field"><span class="pf-field-label">Observed result detail</span>
            <input name="observed_result" maxlength="600"></label>
          <label class="pf-field"><span class="pf-field-label">Attach screenshot / evidence file</span>
            <input type="file" name="attachment_file"></label>
        </div>
      </details>
      <div class="pf-actions"><button type="submit" class="pf-btn pf-btn-primary">Save activity to biography</button></div>
    </form>
  `);
}

export function showCorrectionModal(eventId) {
  openDialog("Append event correction", `
    <p class="pf-note">Corrections never overwrite or delete the original ground-truth event. A linked correction record will be appended.</p>
    <form id="correct-activity-form" data-event="${esc(eventId)}">
      <label class="pf-field"><span class="pf-field-label">Reason for correction *</span>
        <input name="reason" required maxlength="300" placeholder="Clarify observed timestamp or exact message text"></label>
      <label class="pf-field"><span class="pf-field-label">Corrected summary *</span>
        <textarea name="summary" required rows="3" maxlength="2000"></textarea></label>
      <label class="pf-field"><span class="pf-field-label">Corrected observed result</span>
        <input name="observed_result" maxlength="600"></label>
      <button type="submit" class="pf-btn pf-btn-primary">Append correction</button>
    </form>
  `);
}

export function showNewEpochModal(deviceId) {
  openDialog("Start new lifecycle period (Reset / Reprovisioning)", `
    <p class="pf-note">Previous lifecycle accounts, app versions, events, and runs remain preserved under the prior epoch. Accounts and logins are NOT assumed to survive a factory reset.</p>
    <form id="new-epoch-form" data-device="${esc(deviceId)}">
      <label class="pf-field"><span class="pf-field-label">Lifecycle label *</span>
        <input name="label" required maxlength="100" placeholder="Factory reset and new account configuration"></label>
      <label class="pf-field"><span class="pf-field-label">Reason *</span>
        <input name="reason" required maxlength="200" value="Factory reset and reprovisioning"></label>
      <div class="pf-form-grid">
        <label class="pf-field"><span class="pf-field-label">New OS version</span>
          <input name="os_version" maxlength="40"></label>
        <label class="pf-field"><span class="pf-field-label">New build number</span>
          <input name="os_build" maxlength="80"></label>
        <label class="pf-field"><span class="pf-field-label">Security patch</span>
          <input name="security_patch" maxlength="40"></label>
      </div>
      <label class="pf-field"><span class="pf-field-label">Notes</span>
        <textarea name="notes" rows="2" maxlength="1000"></textarea></label>
      <button type="submit" class="pf-btn pf-btn-primary">Start new lifecycle epoch</button>
    </form>
  `);
}

export function showEditConfigModal(deviceId, conflictState = null) {
  const ws = state.workspace;
  if (!ws) return;
  const dev = ws.device;
  const fieldsMap = Object.fromEntries(ws.config_fields.map((c) => [c.key, c]));
  const editableKeys = [
    ["asset_tag", "Asset tag"], ["custodian", "Custodian"], ["location", "Test bench location"],
    ["purpose", "Purpose"], ["category", "Category"], ["storage", "Storage config"],
    ["sim_config", "SIM configuration"], ["sd_card_config", "SD card configuration"],
    ["screen_lock", "Screen lock configuration"], ["developer_options", "Developer options"],
    ["usb_debugging", "USB debugging"], ["wireless_debugging", "Wireless debugging"],
    ["appium_endpoint", "Appium endpoint"],
  ];
  const conflictHtml = conflictState
    ? `<div class="pf-error-summary">Save conflict detected (server is at version ${num(conflictState.version)}). Review current server alias "${esc(conflictState.alias)}" below and resubmit if you intend to overwrite.</div>`
    : "";

  openDialog(`Edit device configuration — ${dev.alias}`, `
    ${conflictHtml}
    <form id="edit-config-form" data-device="${esc(deviceId)}" data-version="${num(conflictState ? conflictState.version : dev.version)}">
      <div class="pf-form-grid">
        <label class="pf-field"><span class="pf-field-label">Friendly device name *</span>
          <input name="alias" required maxlength="80" value="${esc(dev.alias)}"></label>
        ${editableKeys.map(([k, lbl]) =>
          `<label class="pf-field"><span class="pf-field-label">${esc(lbl)}</span>` +
          `<input name="${esc(k)}" maxlength="160" value="${esc(fieldsMap[k]?.manual_value || dev.profile?.[k] || "")}"></label>`
        ).join("")}
      </div>
      <label class="pf-field"><span class="pf-field-label">Operational notes</span>
        <textarea name="notes" rows="3" maxlength="1200">${esc(dev.notes)}</textarea></label>
      <button type="submit" class="pf-btn pf-btn-primary">Save configuration</button>
    </form>
  `);
}

export function showAccountModal(deviceId, existingAccount = null, conflictCurrent = null) {
  const a = existingAccount || {};
  const ver = conflictCurrent ? conflictCurrent.version : (a.version || 1);
  const conflictBanner = conflictCurrent
    ? `<div class="pf-error-summary">Save conflict: server record changed (v${num(conflictCurrent.version)}, status ${esc(conflictCurrent.status)}). Review and resubmit to confirm.</div>`
    : "";
  openDialog(a.id ? "Edit account" : "Add device or app account", `
    ${conflictBanner}
    <p class="pf-note">Store identifiers and vault references only. Never enter passwords, PINs, OTPs, or authentication tokens.</p>
    <form id="account-form" data-device="${esc(deviceId)}" data-account="${esc(a.id || "")}" data-version="${num(ver)}">
      <div class="pf-form-grid">
        <label class="pf-field"><span class="pf-field-label">Scope *</span>
          <select name="scope">
            <option value="primary_device"${a.scope === "primary_device" ? " selected" : ""}>Primary Google / Apple account</option>
            <option value="secondary_device"${a.scope === "secondary_device" ? " selected" : ""}>Secondary device account</option>
            <option value="app_account"${!a.scope || a.scope === "app_account" ? " selected" : ""}>Application account</option>
            <option value="synthetic_external"${a.scope === "synthetic_external" ? " selected" : ""}>External synthetic identity</option>
          </select></label>
        <label class="pf-field"><span class="pf-field-label">App package (blank for device account)</span>
          <input name="app_package" list="app-ids" value="${esc(a.app_package || "")}" placeholder="org.telegram.messenger"></label>
        <label class="pf-field"><span class="pf-field-label">Display name *</span>
          <input name="display_name" required maxlength="120" value="${esc(a.display_name || "")}" placeholder="Farm01"></label>
        <label class="pf-field"><span class="pf-field-label">Login identifier *</span>
          <input name="login_identifier" required maxlength="160" value="${esc(a.login_identifier || "")}" placeholder="farm01@example.test"></label>
        <label class="pf-field"><span class="pf-field-label">Credential vault reference</span>
          <input name="vault_reference" maxlength="160" value="${esc(a.vault_reference || "")}" placeholder="vault://lab/tg-farm01"></label>
        <label class="pf-field"><span class="pf-field-label">Recovery reference</span>
          <input name="recovery_reference" maxlength="160" value="${esc(a.recovery_reference || "")}"></label>
        <label class="pf-field"><span class="pf-field-label">Status</span>
          <select name="status">
            <option value="not_checked"${a.status === "not_checked" ? " selected" : ""}>Not checked</option>
            <option value="configured"${a.status === "configured" ? " selected" : ""}>Configured (unconfirmed)</option>
            <option value="login_confirmed"${a.status === "login_confirmed" ? " selected" : ""}>Login confirmed</option>
            <option value="needs_login"${a.status === "needs_login" ? " selected" : ""}>Needs login</option>
            <option value="locked"${a.status === "locked" ? " selected" : ""}>Locked</option>
          </select></label>
      </div>
      <label class="pf-field"><span class="pf-field-label">Notes</span>
        <textarea name="notes" rows="2" maxlength="600">${esc(a.notes || "")}</textarea></label>
      <button type="submit" class="pf-btn pf-btn-primary">Save account</button>
    </form>
  `);
}

export function showContactModal(ownerAccountId) {
  const otherDevs = state.devices.map((d) =>
    `<option value="${esc(d.id)}">${esc(d.asset_tag || d.id.slice(0, 6))} — ${esc(d.alias)}</option>`
  ).join("");
  openDialog("Add test contact / recipient relationship", `
    <form id="contact-form" data-owner="${esc(ownerAccountId)}">
      <div class="pf-form-grid">
        <label class="pf-field"><span class="pf-field-label">Exact display name as shown in app *</span>
          <input name="exact_display_name" required maxlength="120" placeholder="Farm02 (Lab B)"></label>
        <label class="pf-field"><span class="pf-field-label">Target identifier / username</span>
          <input name="target_identifier" maxlength="160" placeholder="farm02_tg"></label>
        <label class="pf-field"><span class="pf-field-label">Relationship role</span>
          <select name="relationship_type">
            <option value="recipient">Test recipient</option>
            <option value="sender">Test sender</option>
            <option value="group">Test group</option>
          </select></label>
        <label class="pf-field"><span class="pf-field-label">Target device (if in workspace)</span>
          <select name="target_device_id"><option value="">External synthetic identity</option>${otherDevs}</select></label>
      </div>
      <label class="pf-field"><span class="pf-field-label">Notes</span>
        <input name="notes" maxlength="300"></label>
      <button type="submit" class="pf-btn pf-btn-primary">Save relationship</button>
    </form>
  `);
}

export async function showReconcileModal(recId) {
  const list = await api("reconciliations?status=pending");
  const rec = list.find((r) => r.id === recId) || list[0];
  if (!rec) return openDialog("Identity reconciliation", `<p class="pf-empty">No pending identity reconciliations.</p>`);
  const devOpts = state.devices.map((d) =>
    `<option value="${esc(d.id)}">${esc(d.asset_tag || d.id.slice(0, 6))} — ${esc(d.alias)} (${esc(d.model)})</option>`
  ).join("");
  openDialog("Resolve ambiguous device identity", `
    <p class="pf-note">Endpoint <code>${esc(rec.candidate_serial)}</code> (${esc(rec.candidate_transport)}, ${esc(rec.candidate_model)}) could not be safely auto-merged. Choose how to link it.</p>
    <form id="reconcile-form" data-rec="${esc(rec.id)}">
      <label class="pf-field"><span class="pf-field-label">Resolution action *</span>
        <select name="action">
          <option value="link_existing">Link to existing device asset</option>
          <option value="create_new">Register as separate new device asset</option>
          <option value="dismiss">Dismiss candidate</option>
        </select></label>
      <label class="pf-field"><span class="pf-field-label">Target device (if linking existing)</span>
        <select name="device_id"><option value="">Select device…</option>${devOpts}</select></label>
      <label class="pf-field"><span class="pf-field-label">New friendly name (if registering new)</span>
        <input name="alias" value="${esc(rec.candidate_model)}"></label>
      <label class="pf-field"><span class="pf-field-label">Reason / audit note</span>
        <input name="note" required placeholder="Verified physical handset label on bench"></label>
      <button type="submit" class="pf-btn pf-btn-primary">Confirm resolution</button>
    </form>
  `);
}

export function showAttachEvidenceModal(deviceId) {
  openDialog("Attach manual evidence to device", `
    <form id="attach-evidence-form" data-device="${esc(deviceId)}">
      <label class="pf-field"><span class="pf-field-label">Evidence type</span>
        <select name="evidence_type">
          <option value="Screenshot">Screenshot</option>
          <option value="Extraction reference">Extraction reference</option>
          <option value="Log">Log file</option>
          <option value="Manual attachment">Other document / report</option>
        </select></label>
      <label class="pf-field"><span class="pf-field-label">Choose local file *</span>
        <input type="file" name="attachment_file" required></label>
      <button type="submit" class="pf-btn pf-btn-primary">Hash and attach evidence</button>
    </form>
  `);
}
