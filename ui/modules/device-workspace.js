import { esc, phoneDisplayName } from "/modules/text.js";
import { appLogo, platformLogo } from "/icons.js";
import { formatPractitionerTimestamp, listAvailableTimezones } from "/modules/recording-clock.js";

function readDeviceClockInfo(ws, dev, obs) {
  const clk = ws?.clock || dev?.clock || obs?.clock || {};
  const offsetRaw = clk.clock_offset_ms ?? obs?.clock_offset_ms ?? dev?.clock_offset_ms;
  const offsetMs = (offsetRaw === null || offsetRaw === undefined || offsetRaw === "")
    ? null
    : Number(offsetRaw);
  const manualTz = String(clk.timezone || dev?.clock_timezone || dev?.manual_timezone || "").trim();
  const manualIso = String(clk.custom_time_iso || dev?.custom_time_iso || "").trim();
  return {
    observedTime: String(clk.observed_time || clk.device_time_iso || obs?.device_time_iso || obs?.device_time || dev?.device_time_iso || "").trim(),
    observedTimezone: String(clk.observed_timezone || obs?.timezone || dev?.timezone || "").trim(),
    clockOffsetMs: Number.isFinite(offsetMs) ? offsetMs : null,
    manualTimezone: manualTz,
    manualTimeIso: manualIso,
    mode: String(clk.mode || (manualTz || manualIso ? "manual" : "auto")),
  };
}

function formatClockOffsetNotice(offsetMs) {
  if (offsetMs === null || !Number.isFinite(offsetMs)) return "Not measured";
  const absMs = Math.abs(offsetMs);
  const totalSec = Math.round(absMs / 1000);
  if (totalSec === 0) return "Aligned with PC (0s offset)";
  const dir = offsetMs >= 0 ? "ahead of" : "behind";
  const sign = offsetMs >= 0 ? "+" : "-";
  if (totalSec < 60) return `Phone clock is ${sign}${totalSec}s ${dir} PC`;
  const hrs = Math.floor(totalSec / 3600);
  const mins = Math.floor((totalSec % 3600) / 60);
  const secs = totalSec % 60;
  const parts = [];
  if (hrs) parts.push(`${hrs}h`);
  if (mins || hrs) parts.push(`${mins}m`);
  parts.push(`${secs}s`);
  return `Phone clock is ${sign}${parts.join(" ")} ${dir} PC`;
}

function toDatetimeLocalValue(isoStr) {
  const raw = String(isoStr || "").trim();
  if (!raw) return "";
  const directMatch = raw.match(/^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2})(?::(\d{2}))?/);
  if (directMatch && !/[zZ]|[+-]\d{2}:?\d{2}$/.test(raw)) {
    return `${directMatch[1]}:${directMatch[2] || "00"}`;
  }
  const d = new Date(raw);
  if (Number.isNaN(d.getTime())) return directMatch ? `${directMatch[1]}:${directMatch[2] || "00"}` : "";
  const pad = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
}

export function createDeviceWorkspace({
  $, state, devModal, RECIPIENT_FIELDS, appFriendlyNameByPackage, appIdByPackage,
  formatShortTimestamp, inventoryAppName, renderReconcileBannerHtml
}) {
  function renderDeviceConfigModal() {
    const shell = $("#dev-modal-shell");
    if (!shell) return;

    if (devModal.mode === "personas") {
      renderPersonasModalContent(shell);
      return;
    }

    const ws = devModal.workspace;
    if (!ws) return;
    const dev = ws.device || {};
    const obs = ws.overview?.observed || {};
    const ov = devModal.draftOverview || {};
    const df = devModal.draftDefaults || {};
    const defSources = ws.defaults?.sources || {};
    const isOnline = dev.state === "device";
    const platName = dev.platform === "ios" ? "ios" : "android";
    const isSyntheticDev = Boolean(dev.is_synthetic || obs.is_synthetic || String(obs.transport || dev.transport || "") === "Simulated fixture");
    const platLabel = dev.platform === "ios"
      ? `iOS ${obs.os_version || ""}`.trim()
      : (obs.os_version ? `Android ${obs.os_version}` : "Android");
    const mfgLine = [obs.manufacturer || dev.manufacturer || "Handset", platLabel].filter(Boolean).join(" · ");
    const observedBadgeLabel = isSyntheticDev
      ? "Read-only · Synthetic fixture"
      : (platName === "ios" ? "Read-only · Xcode/CoreDevice observed" : "Read-only · ADB observed");
    const serialFieldLabel = platName === "ios" ? "iOS UDID" : "Hardware / ADB serial";
    const coreDeviceId = String(obs.coredevice_id || dev.coredevice_id || "").trim();
    const clockObservedLabel = isSyntheticDev
      ? "Auto · Synthetic fixture"
      : (platName === "ios" ? "Auto · Observed" : "Auto · ADB observed");
    const connPill = isOnline
      ? `<span class="ic-dev-badge ic-dev-badge-online">Connected · ${esc(obs.transport || dev.transport || (platName === "ios" ? "Connected (transport unverified)" : "ADB"))}</span>`
      : `<span class="ic-dev-badge ic-dev-badge-offline">Offline · unavailable for execution</span>`;

    const discardAlert = devModal.confirmDiscard
      ? `<div class="ic-dev-inline-alert ic-dev-inline-alert-warn" role="alert">` +
          `<span><strong>Unsaved profile edits.</strong> Save your changes before ${devModal.pendingAction ? "continuing" : "closing"} or discard them?</span>` +
          `<div style="display:flex;gap:6px;flex-wrap:wrap;">` +
            `<button type="button" class="ic-btn-xs" data-dev-keep-editing>Keep editing</button>` +
            `<button type="button" class="ic-btn-xs ic-pill-danger" data-dev-discard-close>Discard changes</button>` +
            `<button type="button" class="ic-btn-xs ic-btn-primary-xs" data-dev-save-close>${devModal.pendingAction ? "Save &amp; continue" : "Save &amp; close"}</button>` +
          `</div>` +
        `</div>`
      : "";

    const deleteConfirmAlert = devModal.pendingDelete && ["account", "recipient"].includes(devModal.pendingDelete.kind)
      ? `<div id="dev-delete-confirm-bar" class="ic-dev-inline-alert ic-dev-inline-alert-warn" role="alert">` +
          `<span><strong>Delete ${devModal.pendingDelete.kind} '${esc(devModal.pendingDelete.label)}'?</strong> Future scenarios will no longer inherit or select it; historical execution records and captured evidence remain intact.</span>` +
          `<div style="display:flex;gap:6px;flex-wrap:wrap;">` +
            `<button type="button" class="ic-btn-xs" data-dev-del-cancel>Cancel</button>` +
            `<button type="button" class="ic-btn-xs ic-pill-danger" data-dev-del-confirm>Confirm delete</button>` +
          `</div>` +
        `</div>`
      : "";

    const conflictAlert = devModal.conflictError
      ? `<div class="ic-dev-inline-alert ic-dev-inline-alert-err" role="alert">` +
          `<span><strong>Profile update conflict (409):</strong> ${esc(devModal.conflictError)}</span>` +
          `<button type="button" class="ic-btn-xs ic-btn-primary-xs" data-dev-reload-latest>Reload latest profile</button>` +
        `</div>`
      : "";

    const recAlert = (ws.pending_reconciliations || []).length
      ? `<div class="ic-reconcile-banner" style="margin:10px 18px 0;">${renderReconcileBannerHtml(ws.pending_reconciliations, "modal")}</div>`
      : "";

    const tabs = [
      { id: "overview", label: "Overview", count: "" },
      { id: "accounts", label: "Accounts", count: String((ws.accounts || []).length) },
      { id: "applications", label: "Applications", count: String((ws.applications || []).filter((a) => !a.is_system_package).length) },
      { id: "recipients", label: "Recipients", count: String((ws.recipients || []).length) },
      { id: "defaults", label: "Defaults", count: "" },
      { id: "history", label: "History", count: String((ws.history?.items || []).length) },
    ];

    const railHtml = tabs.map((t) =>
      `<button type="button" class="ic-dev-tab-btn" role="tab" aria-selected="${t.id === devModal.tab}" data-dev-tab="${t.id}">` +
        `<span>${esc(t.label)}</span>` +
        (t.count !== "" ? `<span class="ic-dev-tab-cnt">${esc(t.count)}</span>` : "") +
      `</button>`
    ).join("");

    let panelHtml = "";
    if (devModal.tab === "overview") {
      const personaOpts = `<option value="">No assigned persona</option>` +
        (devModal.personas || []).map((p) =>
          `<option value="${esc(p.id)}"${p.id === ov.persona_id ? " selected" : ""}>${esc(p.name)}</option>`
        ).join("");
      const clockInfo = readDeviceClockInfo(ws, dev, obs);
      const hasOffsetWarning = clockInfo.clockOffsetMs !== null && Math.abs(clockInfo.clockOffsetMs) > 5000;
      const offsetSummary = clockInfo.clockOffsetMs !== null ? formatClockOffsetNotice(clockInfo.clockOffsetMs) : "Not measured";
      const tzDatalistOpts = listAvailableTimezones()
        .map((tz) => `<option value="${esc(tz.id)}">${esc(tz.label)}</option>`)
        .join("");
      const customTimeVal = toDatetimeLocalValue(clockInfo.manualTimeIso);
      const isManualClock = clockInfo.mode === "manual" || Boolean(clockInfo.manualTimezone || clockInfo.manualTimeIso);
      panelHtml = `
        <div class="ic-dev-section-card">
          <div class="ic-dev-section-head">
            <h3>Practitioner-defined profile</h3>
            <span class="ic-dev-badge">Editable</span>
          </div>
          <div class="ic-field-row">
            <div class="ic-field">
              <label for="dev-ov-alias">Friendly name *</label>
              <input id="dev-ov-alias" data-ov-field="alias" type="text" maxlength="80" value="${esc(ov.alias)}">
            </div>
            <div class="ic-field">
              <label for="dev-ov-purpose">Purpose / role</label>
              <input id="dev-ov-purpose" data-ov-field="purpose" type="text" maxlength="160" placeholder="e.g. Sender handset, Acquisition control" value="${esc(ov.purpose)}">
            </div>
          </div>
          <div class="ic-field-row">
            <div class="ic-field">
              <label for="dev-ov-persona">Assigned test persona</label>
              <div style="display:flex;gap:6px;align-items:center;">
                <select id="dev-ov-persona" data-ov-field="persona_id" style="flex:1;min-width:0;">${personaOpts}</select>
                <button type="button" class="ic-btn-xs" data-open-personas="new">+ New persona</button>
              </div>
            </div>
            <div class="ic-field">
              <label for="dev-ov-category">Category</label>
              <input id="dev-ov-category" data-ov-field="category" type="text" maxlength="80" placeholder="Research phone" value="${esc(ov.category)}">
            </div>
          </div>
          <div class="ic-field">
            <label for="dev-ov-notes">Operational notes</label>
            <textarea id="dev-ov-notes" data-ov-field="notes" rows="2" maxlength="1200" placeholder="Non-secret bench setup notes…">${esc(ov.notes)}</textarea>
          </div>
        </div>

        <div class="ic-dev-section-card ic-dev-readonly-card">
          <div class="ic-dev-section-head">
            <h3>Discovered hardware information</h3>
            <span class="ic-dev-badge">${esc(observedBadgeLabel)}</span>
          </div>
          <div class="ic-dev-kv-grid">
            <div class="ic-dev-kv"><span class="ic-dev-kv-lbl">Manufacturer</span><span class="ic-dev-kv-val">${esc(obs.manufacturer || "—")}</span></div>
            <div class="ic-dev-kv"><span class="ic-dev-kv-lbl">Model</span><span class="ic-dev-kv-val">${esc(obs.model || "—")}</span></div>
            <div class="ic-dev-kv"><span class="ic-dev-kv-lbl">OS version</span><span class="ic-dev-kv-val" style="display:inline-flex;align-items:center;gap:5px;">${platformLogo(platName, 13)}<span>${esc(platLabel || "—")}</span></span></div>
            <div class="ic-dev-kv"><span class="ic-dev-kv-lbl">Build</span><span class="ic-dev-kv-val"><code>${esc(obs.os_build || "—")}</code></span></div>
            <div class="ic-dev-kv"><span class="ic-dev-kv-lbl">Connection</span><span class="ic-dev-kv-val">${esc(obs.connection_state || "Not observed")}${obs.transport ? ` · ${esc(obs.transport)}` : ""}</span></div>
            <div class="ic-dev-kv"><span class="ic-dev-kv-lbl">${esc(serialFieldLabel)}</span><span class="ic-dev-kv-val"><code>${esc(obs.serial || obs.hardware_id || "—")}</code></span></div>
            ${platName === "ios" && coreDeviceId ? `<div class="ic-dev-kv"><span class="ic-dev-kv-lbl">CoreDevice ID</span><span class="ic-dev-kv-val"><code>${esc(coreDeviceId)}</code></span></div>` : ""}
            <div class="ic-dev-kv"><span class="ic-dev-kv-lbl">Last observed</span><span class="ic-dev-kv-val">${esc(obs.last_seen ? formatPractitionerTimestamp(obs.last_seen) : "Never observed")}</span></div>
            <div class="ic-dev-kv"><span class="ic-dev-kv-lbl">Profile identity</span><span class="ic-dev-kv-val"><code>${esc(dev.id)}</code> · period <code>${esc(ws.selected_epoch_id || ws.active_epoch_id || "—")}</code></span></div>
          </div>
        </div>

        <form id="dev-clock-form" class="ic-dev-section-card">
          <div class="ic-dev-section-head">
            <h3>Phone clock &amp; timezone</h3>
            <span class="ic-dev-badge">${isManualClock ? "Manual override" : esc(clockObservedLabel)}</span>
          </div>
          <div class="ic-dev-kv-grid" style="margin-bottom:8px;">
            <div class="ic-dev-kv"><span class="ic-dev-kv-lbl">Observed phone time</span><span class="ic-dev-kv-val">${esc(clockInfo.observedTime ? formatPractitionerTimestamp(clockInfo.observedTime, clockInfo.observedTimezone || undefined) : "Not observed")}</span></div>
            <div class="ic-dev-kv"><span class="ic-dev-kv-lbl">Observed timezone</span><span class="ic-dev-kv-val"><code>${esc(clockInfo.observedTimezone || "—")}</code></span></div>
            <div class="ic-dev-kv" style="grid-column:1 / -1;"><span class="ic-dev-kv-lbl">Offset vs PC</span><span class="ic-dev-kv-val">${esc(offsetSummary)}</span></div>
          </div>
          ${hasOffsetWarning ? `<div class="ic-dev-inline-alert ic-dev-inline-alert-warn" role="status" style="margin:6px 0 10px;">
            <span><strong>Clock offset noticed:</strong> ${esc(offsetSummary)}. Phone timestamps may differ from this PC; this does not block execution.</span>
          </div>` : ""}
          <div class="ic-field-row">
            <div class="ic-field">
              <label for="dev-clock-tz">Timezone (optional override)</label>
              <input id="dev-clock-tz" name="timezone" type="text" list="dev-clock-tz-list" maxlength="80" placeholder="e.g. Europe/London or UTC" value="${esc(clockInfo.manualTimezone)}">
              <datalist id="dev-clock-tz-list">${tzDatalistOpts}</datalist>
            </div>
            <div class="ic-field">
              <label for="dev-clock-custom-time">Custom phone date/time (optional)</label>
              <input id="dev-clock-custom-time" name="custom_time_iso" type="datetime-local" step="1" value="${esc(customTimeVal)}">
            </div>
          </div>
          <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;margin-top:4px;">
            <span class="ic-muted" style="font-size:11.5px;">Saves immediately. Useful for iOS phones or intentionally backdated test devices.</span>
            <div style="display:flex;gap:6px;flex-wrap:wrap;">
              <button type="button" class="ic-btn-xs" data-dev-clock-clear>${platName === "ios" ? "Use auto" : "Use auto (ADB)"}</button>
              <button type="submit" class="ic-pill ic-pill-run" data-dev-clock-save>Save clock</button>
            </div>
          </div>
        </form>

        ${(ws.pending_version_changes || []).length ? `<div class="ic-dev-section-card" id="dev-version-changes-card">
          <div class="ic-dev-section-head">
            <h3>Detected app &amp; OS updates</h3>
            <span class="ic-dev-badge ic-dev-badge-warn">${(ws.pending_version_changes || []).length} to confirm</span>
          </div>
          <p class="ic-muted" style="margin:0 0 8px;">Confirm when each update was installed so your Journal timeline matches the handset before extraction.</p>
          ${(ws.pending_version_changes || []).map((vc) => {
            const rawTs = String(vc.details?.adb_updated_at || vc.details?.observed_at || vc.created_at || "").trim();
            const dtMatch = rawTs.match(/^(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2}(?::\d{2})?)/);
            const dtLocalVal = dtMatch ? `${dtMatch[1]}T${dtMatch[2].length === 5 ? dtMatch[2] + ":00" : dtMatch[2]}` : "";
            return `<div class="ic-dev-item-row" data-ver-row="${esc(vc.id)}" style="flex-direction:column;align-items:stretch;gap:8px;">
              <div>
                <strong>${esc(vc.title || "Update detected")}</strong>
                ${vc.detail ? `<div class="ic-muted">${esc(vc.detail)}</div>` : ""}
              </div>
              <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
                <label class="ic-muted" for="ver-dt-${esc(vc.id)}" style="font-size:11.5px;">Installed at</label>
                <input id="ver-dt-${esc(vc.id)}" type="datetime-local" step="1" data-ver-input="${esc(vc.id)}" value="${esc(dtLocalVal)}">
                <button type="button" class="ic-btn-xs ic-btn-primary-xs" data-ver-confirm="${esc(vc.id)}">Save install date to Journal</button>
                <button type="button" class="ic-btn-xs" data-ver-dismiss="${esc(vc.id)}">Dismiss</button>
              </div>
            </div>`;
          }).join("")}
        </div>` : ""}

        <form id="dev-epoch-form" class="ic-dev-section-card">
          <div class="ic-dev-section-head">
            <h3>Factory wipe &amp; archive lifecycle</h3>
            <span class="ic-dev-badge">Archive only · does not wipe phone</span>
          </div>
          <p class="ic-muted" style="margin:0 0 8px;">Canvas does not wipe the handset itself. After wiping or reprovisioning this phone, use this to close the current lifecycle, archive its previous logs, and start a fresh lifecycle.</p>
          <div class="ic-field-row" style="align-items:end;">
            <div class="ic-field" style="margin:0;">
              <label for="dev-epoch-reason">Reason</label>
              <input id="dev-epoch-reason" name="reason" type="text" maxlength="160" value="Factory wipe / reprovisioned" placeholder="Factory wipe / reprovisioned">
            </div>
            <button type="submit" class="ic-pill">Archive logs &amp; start new lifecycle</button>
          </div>
        </form>`;
    } else if (devModal.tab === "accounts") {
      const accounts = ws.accounts || [];
      const devPlat = (dev.platform || "android").toLowerCase();
      const editingAcct = devModal.editingAccountId ? accounts.find((a) => a.id === devModal.editingAccountId) : null;
      const showAcctForm = Boolean(editingAcct || devModal.showAddAccountForm);
      const pkgOptions = [];
      const seenPkg = new Set();
      for (const aid of state.appIds) {
        const a = state.apps[aid];
        if (a?.platform && a.platform.toLowerCase() !== devPlat) continue;
        if (a?.package && !seenPkg.has(a.package)) {
          seenPkg.add(a.package);
          pkgOptions.push({ pkg: a.package, name: inventoryAppName(a) });
        }
      }
      for (const inst of ws.applications || []) {
        if (inst.package && !inst.is_system_package && !seenPkg.has(inst.package)) {
          seenPkg.add(inst.package);
          pkgOptions.push({ pkg: inst.package, name: inst.friendly_name || inst.app_name || inst.package });
        }
      }
      if (editingAcct?.app_package && !seenPkg.has(editingAcct.app_package)) {
        seenPkg.add(editingAcct.app_package);
        pkgOptions.push({ pkg: editingAcct.app_package, name: appFriendlyNameByPackage(editingAcct.app_package) || editingAcct.app_package });
      }
      const acctRows = accounts.length
        ? accounts.map((a) => {
            const aid = appIdByPackage(a.app_package);
            const appName = a.scope === "primary_device"
              ? "Primary device account"
              : (appFriendlyNameByPackage(a.app_package) || a.app_package || "App account");
            const logoHtml = aid ? appLogo(aid, 24, appName) : appLogo(a.app_package || appName, 24, appName);
            const identityLine = a.login_identifier || a.app_package || a.scope;
            const loginNote = a.login_confirmed
              ? `Confirmed identity${a.last_confirmed_at ? ` · ${formatShortTimestamp(a.last_confirmed_at)}` : ""}`
              : "Configured identity · Active login not confirmed";
            return `<div class="ic-dev-item-row">` +
              `<div class="ic-dev-item-main">` +
                logoHtml +
                `<div style="min-width:0;">` +
                  `<div><strong>${esc(appName)}${a.display_name ? ` — ${esc(a.display_name)}` : ""}</strong></div>` +
                  `<div class="ic-muted">${esc(identityLine)}</div>` +
                  `<div class="ic-muted" style="font-size:11px;margin-top:2px;">${esc(loginNote)}</div>` +
                `</div>` +
              `</div>` +
              `<div class="ic-dev-item-actions">` +
                (!a.login_confirmed ? `<button type="button" class="ic-btn-xs" data-acct-confirm="${esc(a.id)}" title="Mark that you manually verified this account is logged in on the handset">Confirm login</button>` : "") +
                `<button type="button" class="ic-btn-xs" data-acct-edit="${esc(a.id)}" aria-label="Edit account ${esc(a.display_name || identityLine)}" title="Edit account">✎ Edit</button>` +
                `<button type="button" class="ic-btn-xs ic-pill-danger" data-acct-delete="${esc(a.id)}" aria-label="Delete account ${esc(a.display_name || identityLine)}">Delete</button>` +
              `</div>` +
            `</div>`;
          }).join("")
        : `<p class="ic-muted">No test accounts added for this phone yet.</p>`;

      const editPkg = editingAcct?.app_package || "";
      const pkgSelectOpts = `<option value="">Select application package…</option>` +
        pkgOptions.map((o) => `<option value="${esc(o.pkg)}"${o.pkg === editPkg ? " selected" : ""}>${esc(o.name)} (${esc(o.pkg)})</option>`).join("");

      const acctFormHtml = showAcctForm ? `
        <form id="dev-acct-form" class="ic-dev-section-card">
          <div class="ic-dev-section-head">
            <h3>${editingAcct ? "Edit test account" : "Add test account"}</h3>
            <button type="button" class="ic-btn-xs" data-acct-cancel-edit>Cancel</button>
          </div>
          <input type="hidden" name="acct_id" value="${esc(editingAcct?.id || "")}">
          <input type="hidden" name="acct_ver" value="${esc(editingAcct?.version ?? "")}">
          <div class="ic-field-row">
            <div class="ic-field">
              <label for="acct-pkg-sel">Application package *</label>
              <select id="acct-pkg-sel" name="app_package">${pkgSelectOpts}</select>
            </div>
            <div class="ic-field">
              <label for="acct-scope">Account scope</label>
              <select id="acct-scope" name="scope">
                <option value="app_account"${(editingAcct?.scope || "app_account") === "app_account" ? " selected" : ""}>Application account</option>
                <option value="primary_device"${editingAcct?.scope === "primary_device" ? " selected" : ""}>Primary device account</option>
                <option value="secondary_device"${editingAcct?.scope === "secondary_device" ? " selected" : ""}>Secondary device account</option>
              </select>
            </div>
          </div>
          <div class="ic-field-row">
            <div class="ic-field">
              <label for="acct-disp">Display name *</label>
              <input id="acct-disp" name="display_name" type="text" maxlength="160" placeholder="e.g. Alice" value="${esc(editingAcct?.display_name || "")}">
            </div>
            <div class="ic-field">
              <label for="acct-ident">Login identifier / handle *</label>
              <input id="acct-ident" name="login_identifier" type="text" maxlength="160" placeholder="e.g. +31600000001 or @test_alice" value="${esc(editingAcct?.login_identifier || "")}">
            </div>
          </div>
          <div class="ic-dialog-actions" style="margin-top:4px;">
            <button type="submit" class="ic-pill ic-pill-run">${editingAcct ? "Update account" : "Save account"}</button>
          </div>
        </form>` : "";

      panelHtml = `
        <div class="ic-dev-section-card">
          <div class="ic-dev-section-head">
            <div>
              <h3>Accounts (${accounts.length})</h3>
              <div class="ic-muted" style="font-size:11.5px;">Test identities configured for this handset</div>
            </div>
            ${!showAcctForm ? `<button type="button" id="dev-add-acct-toggle-btn" class="ic-pill" data-acct-show-form>+ Add account</button>` : ""}
          </div>
          ${acctRows}
        </div>
        ${acctFormHtml}
        <div class="ic-dev-notice" style="margin-bottom:0;">
          Accounts describe test identities. Sign in separately on the handset. Passwords, OTPs and authentication tokens are not stored.
        </div>`;
    } else if (devModal.tab === "applications") {
      const allApps = ws.applications || [];
      const userAppsCount = allApps.filter((a) => !a.is_system_package).length;
      const sysCount = allApps.filter((a) => a.is_system_package === true).length;
      const q = (devModal.appSearch || "").trim().toLowerCase();
      const filtered = allApps.filter((a) => {
        if (!devModal.showSystemPackages && a.is_system_package === true) return false;
        if (devModal.appFilter === "integrated" && !a.puma_available) return false;
        if (devModal.appFilter === "drift" && a.compatibility_status !== "version_drift") return false;
        if (devModal.appFilter === "unintegrated" && a.puma_available) return false;
        if (q) {
          const hay = `${a.friendly_name || ""} ${a.app_name || ""} ${a.package || ""}`.toLowerCase();
          if (!hay.includes(q)) return false;
        }
        return true;
      });
      const sysHiddenCount = !devModal.showSystemPackages ? sysCount : 0;

      const appRows = filtered.length
        ? `<div class="ic-app-settings-list">` + filtered.map((a) => {
            const dispName = a.friendly_name || (a.app_name && a.app_name !== a.package ? a.app_name : "") || a.package;
            const verTxt = a.version_name ? `Version ${a.version_name}` : "Version not reported";
            const rightTxt = a.compatibility_status === "version_drift"
              ? `Version drift${a.supported_version ? ` (pinned ${a.supported_version})` : ""}`
              : a.puma_available
                ? (a.origin === "Custom" ? "Custom integration" : "Integrated")
                : "Unintegrated";
            const rightCls = a.compatibility_status === "version_drift"
              ? "is-drift"
              : a.puma_available
                ? "is-integrated"
                : "is-unintegrated";
            const logoHtml = appLogo(a.puma_app_id || a.package, 28, dispName);
            return `<div class="ic-app-settings-row">` +
              `<div class="ic-app-settings-main">` +
                logoHtml +
                `<div class="ic-app-settings-copy">` +
                  `<div class="ic-app-settings-title">${esc(dispName)}${a.is_system_package ? ` <span class="ic-muted" style="font-weight:400;">(System)</span>` : ""}</div>` +
                  `<div class="ic-app-settings-pkg"><code>${esc(a.package)}</code></div>` +
                  `<div class="ic-app-settings-ver">${esc(verTxt)}${a.verified_physical ? " · Catalogue reports prior phone testing" : ""}</div>` +
                `</div>` +
              `</div>` +
              `<div class="ic-app-settings-right ${rightCls}">${esc(rightTxt)}</div>` +
            `</div>`;
          }).join("") + `</div>`
        : `<p class="ic-muted">No matching applications${sysHiddenCount ? ` (${sysHiddenCount} system packages hidden)` : ""}.</p>`;

      panelHtml = `
        <div class="ic-dev-section-head" style="margin-bottom:8px;">
          <h3>Applications</h3>
          <span class="ic-muted" style="font-size:12px;">${userAppsCount} user application${userAppsCount === 1 ? "" : "s"}</span>
        </div>
        <div class="ic-field" style="margin-bottom:8px;">
          <input id="dev-app-search" type="search" value="${esc(devModal.appSearch)}" placeholder="Search applications…" aria-label="Search device applications">
        </div>
        <div class="ic-dev-filter-bar">
          <div class="ic-dev-filter-pills" role="group" aria-label="Filter applications">
            ${[["all", "All"], ["integrated", "Integrated"], ["drift", "Version drift"], ["unintegrated", "Unintegrated"]].map(([k, lbl]) =>
              `<button type="button" class="ic-chip${devModal.appFilter === k ? " ic-chip-active" : ""}" data-app-filter="${k}">${lbl}</button>`
            ).join("")}
          </div>
        </div>
        <div>${appRows}</div>
        <label class="ic-field-inline" style="margin-top:10px;">
          <input type="checkbox" id="dev-show-sys-pkgs"${devModal.showSystemPackages ? " checked" : ""}>
          <span>Show system packages (${sysCount})</span>
        </label>`;
    } else if (devModal.tab === "recipients") {
      const recips = ws.recipients || [];
      const accounts = ws.accounts || [];
      const devPlat = (dev.platform || "android").toLowerCase();
      const appPkgs = new Map();
      const msgApps = [];
      for (const aid of state.appIds) {
        const a = state.apps[aid];
        if (!a?.package || a.package === "com.android.vending") continue;
        if (a.platform && a.platform.toLowerCase() !== devPlat) continue;
        const hasRecip = a.actions?.some((act) =>
          act.requires_recipient || (act.fields || []).some((fld) => RECIPIENT_FIELDS.has(fld.name))
        );
        if (a.requires_account || hasRecip) {
          msgApps.push(a);
        }
      }
      const labelCounts = {};
      for (const a of msgApps) {
        const base = inventoryAppName(a);
        labelCounts[base] = (labelCounts[base] || 0) + 1;
      }
      for (const a of msgApps) {
        const base = inventoryAppName(a);
        const disp = labelCounts[base] > 1 && a.platform ? `${base} (${a.platform === "ios" ? "iOS" : "Android"})` : base;
        appPkgs.set(a.package, disp);
      }
      for (const r of recips) {
        if (r.app_package && !appPkgs.has(r.app_package)) {
          appPkgs.set(r.app_package, r.app_name || appFriendlyNameByPackage(r.app_package) || r.app_package);
        }
      }
      const rq = (devModal.recipSearch || "").trim().toLowerCase();
      const filteredRecips = recips.filter((r) => {
        if (devModal.recipAppFilter !== "all" && r.app_package !== devModal.recipAppFilter) return false;
        if (rq) {
          const hay = `${r.exact_display_name || ""} ${r.target_identifier || ""} ${r.app_name || ""} ${r.target_persona_name || ""}`.toLowerCase();
          if (!hay.includes(rq)) return false;
        }
        return true;
      });

      const recipRows = filteredRecips.length
        ? filteredRecips.map((r) => {
            const initial = (String(r.exact_display_name || r.target_identifier || "?").trim()[0] || "?").toUpperCase();
            return `<div class="ic-dev-item-row">` +
              `<div class="ic-dev-item-main">` +
                `<span class="ic-dev-avatar" aria-hidden="true">${esc(initial)}</span>` +
                `<div style="min-width:0;">` +
                  `<div><strong>${esc(r.exact_display_name)}</strong>${r.target_identifier ? ` <span class="ic-muted">· <code>${esc(r.target_identifier)}</code></span>` : ""}</div>` +
                  `<div class="ic-muted">${esc(r.app_name || r.app_package)} · Owner: ${esc(r.owner_account_display || r.owner_account_login || "Account")}${r.notes ? ` · Group/Notes: ${esc(r.notes)}` : ""}</div>` +
                  `<div class="ic-dev-row-badges" style="margin-top:4px;">` +
                    (r.target_persona_name ? `<span class="ic-dev-badge ic-dev-badge-persona">Persona: ${esc(r.target_persona_name)}</span>` : "") +
                    (r.target_device_alias ? `<span class="ic-dev-badge">${esc(r.target_device_alias)}</span>` : "") +
                  `</div>` +
                `</div>` +
              `</div>` +
              `<div class="ic-dev-item-actions">` +
                `<button type="button" class="ic-btn-xs ic-pill-danger" data-recip-delete="${esc(r.id)}" title="Remove recipient" aria-label="Delete recipient ${esc(r.exact_display_name)}">Delete</button>` +
              `</div>` +
            `</div>`;
          }).join("")
        : `<p class="ic-muted">No configured recipients match the current filter.</p>`;

      const defaultPkg = (devModal.recipAppFilter !== "all" && appPkgs.has(devModal.recipAppFilter))
        ? devModal.recipAppFilter
        : (Array.from(appPkgs.keys())[0] || "");
      const pkgOpts = Array.from(appPkgs.entries()).map(([pkg, lbl]) =>
        `<option value="${esc(pkg)}"${pkg === defaultPkg ? " selected" : ""}>${esc(lbl)} (${esc(pkg)})</option>`
      ).join("");
      const acctOpts = accounts.map((a) =>
        `<option value="${esc(a.id)}"${a.app_package === defaultPkg ? " selected" : ""}>${esc(a.display_name || a.login_identifier)} (${esc(appFriendlyNameByPackage(a.app_package) || a.scope)})</option>`
      ).join("");
      const personaOpts = `<option value="">None</option>` + (devModal.personas || []).map((p) =>
        `<option value="${esc(p.id)}">${esc(p.name)}</option>`
      ).join("");
      const otherPhones = (state.devices || []).filter((d) => d?.id && d.id !== devModal.deviceId);
      const linkPhoneOpts = `<option value="">No linked phone</option>` + otherPhones.map((d) => {
        const statusTxt = d.state === "device" ? "connected" : "known / offline";
        return `<option value="${esc(d.id)}">${esc(phoneDisplayName(d, state.devices))} (${statusTxt})</option>`;
      }).join("");

      const quickAcctHtml = (!accounts.length || devModal.showQuickRecipAccount) ? `
        <form id="dev-quick-acct-form" class="ic-dev-section-card ic-dev-readonly-card">
          <div class="ic-dev-section-head">
            <h3>Quick-create owner account</h3>
            ${accounts.length ? `<button type="button" class="ic-btn-xs" data-recip-hide-quick-acct>Cancel</button>` : ""}
          </div>
          <div class="ic-field-row">
            <div class="ic-field">
              <label for="qacct-pkg-sel">Application *</label>
              <select id="qacct-pkg-sel" name="app_package">${pkgOpts}</select>
            </div>
            <div class="ic-field">
              <label for="qacct-disp">Account display name *</label>
              <input id="qacct-disp" name="display_name" type="text" maxlength="160" placeholder="e.g. Alice">
            </div>
          </div>
          <div class="ic-field-row">
            <div class="ic-field">
              <label for="qacct-ident">Login identifier / handle *</label>
              <input id="qacct-ident" name="login_identifier" type="text" maxlength="160" placeholder="e.g. +31600000001 or @test_alice">
            </div>
            <div class="ic-field" style="justify-content:flex-end;">
              <button type="submit" class="ic-pill ic-pill-run">Create &amp; select account</button>
            </div>
          </div>
        </form>` : "";

      panelHtml = `
        <div class="ic-dev-notice">
          <strong>Advisory suggestions only:</strong> Known recipients populate suggestions inside action configuration cards. Manual recipient values always remain allowed.
        </div>
        <div class="ic-dev-filter-bar">
          <div class="ic-dev-filter-pills" role="group" aria-label="Filter recipients by application">
            <button type="button" class="ic-chip${devModal.recipAppFilter === "all" ? " ic-chip-active" : ""}" data-recip-app="all">All</button>
            ${Array.from(appPkgs.entries()).map(([pkg, lbl]) =>
              `<button type="button" class="ic-chip${devModal.recipAppFilter === pkg ? " ic-chip-active" : ""}" data-recip-app="${esc(pkg)}">${esc(lbl)}</button>`
            ).join("")}
          </div>
        </div>
        <div class="ic-field">
          <input id="dev-recip-search" type="search" value="${esc(devModal.recipSearch)}" placeholder="Search known recipients…" aria-label="Search known recipients">
        </div>
        <div class="ic-dev-section-card">
          <div class="ic-dev-section-head"><h3>Known recipients (${filteredRecips.length})</h3></div>
          ${recipRows}
        </div>
        ${quickAcctHtml}
        <form id="dev-recip-form" class="ic-dev-section-card">
          <div class="ic-dev-section-head">
            <h3>+ Add recipient</h3>
            ${accounts.length && !devModal.showQuickRecipAccount ? `<button type="button" class="ic-btn-xs" data-recip-show-quick-acct>+ New owner account</button>` : ""}
          </div>
          ${accounts.length ? `
            <div class="ic-field-row">
              <div class="ic-field">
                <label for="recip-app-pkg">Application *</label>
                <select id="recip-app-pkg" name="app_package">${pkgOpts}</select>
              </div>
              <div class="ic-field">
                <label for="recip-owner-acct">Owner device account *</label>
                <select id="recip-owner-acct" name="owner_account_id">${acctOpts}</select>
              </div>
            </div>
            <div class="ic-field">
              <label for="recip-cross-search">Search saved accounts &amp; contacts</label>
              <input id="recip-cross-search" type="search" autocomplete="off" placeholder="Search by name, handle, or phone across all phones…" aria-describedby="recip-cross-help">
              <div id="recip-cross-help" class="ic-muted" style="font-size:11.5px;margin-top:2px;">Matches across connected and previously known phones. Select a match to fill details below.</div>
              <div id="recip-cross-results" role="listbox" aria-label="Matching accounts and contacts" style="display:flex;flex-direction:column;gap:4px;margin-top:6px;"></div>
            </div>
            <div class="ic-field-row">
              <div class="ic-field">
                <label for="recip-name">Exact display name *</label>
                <input id="recip-name" name="exact_display_name" type="text" maxlength="160" placeholder="e.g. Bob Test">
              </div>
              <div class="ic-field">
                <label for="recip-ident">Target identifier (phone / handle)</label>
                <input id="recip-ident" name="target_identifier" type="text" maxlength="160" placeholder="e.g. +31600000002 or @bob">
              </div>
            </div>
            <div class="ic-field-row">
              <div class="ic-field">
                <label for="recip-persona">Linked test persona</label>
                <select id="recip-persona" name="target_persona_id">${personaOpts}</select>
              </div>
              <div class="ic-field">
                <label for="recip-group">Group / chat identifier (optional)</label>
                <input id="recip-group" name="group_identifier" type="text" maxlength="160" placeholder="e.g. Bench Group A">
              </div>
            </div>
            <div class="ic-field-row">
              <div class="ic-field">
                <label for="recip-link-phone">Link to phone (optional)</label>
                <select id="recip-link-phone" name="target_device_id">${linkPhoneOpts}</select>
                <p class="ic-muted" style="font-size:11.5px;margin:2px 0 0;">Lists all connected and previously known phones except this one.</p>
              </div>
              <div class="ic-field">
                <label for="recip-peer-account">Linked account on another phone (optional)</label>
                <select id="recip-peer-account" name="target_account_id" aria-describedby="recip-peer-help"><option value="">No linked account</option></select>
                <p id="recip-peer-help" class="ic-muted" style="font-size:11.5px;margin:2px 0 0;">Choose the matching account if the plan specifies a target phone.</p>
              </div>
            </div>
            <label class="ic-field-inline" style="margin:2px 0 8px;">
              <input type="checkbox" id="recip-create-target-account" name="create_target_account" value="1">
              <span>Also save this handle onto the linked phone's account</span>
            </label>
            <div class="ic-dialog-actions" style="margin-top:4px;">
              <button type="submit" class="ic-pill ic-pill-run">Add recipient</button>
            </div>`
          : `<p class="ic-muted">Create an owner account above or <button type="button" class="ic-btn-xs" data-recip-goto-accounts>open the Accounts tab</button> first so recipients can bind to a handset identity.</p>`}
        </form>`;
    } else if (devModal.tab === "defaults") {
      const srcBadge = (k) => defSources[k] === "configured"
        ? `<span class="ic-prov-pill ic-prov-pill-cfg">Explicitly configured</span>`
        : `<span class="ic-prov-pill">Inherited</span>`;
      const ip = df.interruption_policy || {};
      panelHtml = `
        <div class="ic-dev-section-card">
          <div class="ic-dev-section-head">
            <h3>Execution defaults</h3>
            <button type="button" class="ic-btn-xs" data-dev-reset-defaults>Reset to inherited</button>
          </div>
          <div class="ic-field-row">
            <div class="ic-field">
              <label for="dev-def-timeout">Default navigation timeout (seconds) ${srcBadge("timeout_s")}</label>
              <input id="dev-def-timeout" data-def-field="timeout_s" type="number" min="5" max="1800" value="${Number(df.timeout_s ?? 120)}">
            </div>
            <div class="ic-field">
              <label for="dev-def-onfail">Failure handling ${srcBadge("on_failure")}</label>
              <select id="dev-def-onfail" data-def-field="on_failure">
                <option value="stop"${df.on_failure === "stop" ? " selected" : ""}>Stop scenario</option>
                <option value="continue"${df.on_failure === "continue" ? " selected" : ""}>Continue other branches</option>
                <option value="skip_dependents"${df.on_failure === "skip_dependents" ? " selected" : ""}>Skip dependents</option>
              </select>
            </div>
          </div>
          <label class="ic-switch"><span>Capture screenshot ${srcBadge("capture_screenshot")}</span><input type="checkbox" data-def-bool="capture_screenshot"${df.capture_screenshot ? " checked" : ""}><span class="ic-switch-ui" aria-hidden="true"></span></label>
          <label class="ic-switch"><span>Record GTL logs ${srcBadge("record_gtl")}</span><input type="checkbox" data-def-bool="record_gtl"${df.record_gtl ? " checked" : ""}><span class="ic-switch-ui" aria-hidden="true"></span></label>
          <label class="ic-switch"><span>Require matching app version ${srcBadge("require_app_version")}</span><input type="checkbox" data-def-bool="require_app_version"${df.require_app_version ? " checked" : ""}><span class="ic-switch-ui" aria-hidden="true"></span></label>
        </div>
        <div class="ic-dev-section-card">
          <div class="ic-dev-section-head">
            <h3>Interruption policy</h3>
            ${srcBadge("interruption_policy")}
          </div>
          <div class="ic-field-row">
            <div class="ic-field">
              <label for="dev-ip-default">Default-app prompts</label>
              <select id="dev-ip-default" data-def-ip="default_app">
                <option value="dismiss"${ip.default_app === "dismiss" ? " selected" : ""}>Dismiss</option>
                <option value="stop"${ip.default_app === "stop" ? " selected" : ""}>Stop with diagnostic</option>
              </select>
            </div>
            <div class="ic-field">
              <label for="dev-ip-notif">Notification prompts</label>
              <select id="dev-ip-notif" data-def-ip="notifications">
                <option value="dismiss"${ip.notifications === "dismiss" ? " selected" : ""}>Dismiss</option>
                <option value="deny"${ip.notifications === "deny" ? " selected" : ""}>Deny</option>
                <option value="stop"${ip.notifications === "stop" ? " selected" : ""}>Stop with diagnostic</option>
              </select>
            </div>
          </div>
          <div class="ic-field-row">
            <div class="ic-field">
              <label for="dev-ip-perm">OS permission prompts</label>
              <select id="dev-ip-perm" data-def-ip="permissions" aria-describedby="dev-ip-perm-help">
                <option value="stop"${ip.permissions === "stop" ? " selected" : ""}>Stop with diagnostic</option>
                <option value="deny"${ip.permissions === "deny" ? " selected" : ""}>Deny</option>
                <option value="manual"${ip.permissions === "manual" ? " selected" : ""}>Pause for operator</option>
              </select>
              <small id="dev-ip-perm-help" class="ic-muted">Canvas never grants OS permissions automatically.</small>
            </div>
            <div class="ic-field">
              <label for="dev-ip-session">Session expiry / verification</label>
              <select id="dev-ip-session" data-def-ip="session">
                <option value="stop"${ip.session === "stop" ? " selected" : ""}>Stop with diagnostic</option>
                <option value="manual"${ip.session === "manual" ? " selected" : ""}>Pause for operator</option>
              </select>
            </div>
          </div>
        </div>`;
    } else if (devModal.tab === "history") {
      const items = ws.history?.items || [];
      const epochs = ws.epochs || [];
      const activeEp = epochs.find((ep) => ep.id === (ws.selected_epoch_id || ws.active_epoch_id));
      const epochSelect = epochs.length > 1
        ? `<div class="ic-field" style="margin-bottom:8px;"><label for="dev-hist-epoch">Profile period</label><select id="dev-hist-epoch">${epochs.map((ep) =>
            `<option value="${esc(ep.id)}"${ep.id === ws.selected_epoch_id ? " selected" : ""}>${esc(ep.label)}${ep.is_active ? " (active)" : ""}</option>`
          ).join("")}</select></div>`
        : "";
      const devDisplay = ov.alias || dev.alias || dev.model || "Device";
      const histRows = items.length
        ? `<div class="ic-hist-timeline">` + items.map((ev) => {
            const d = ev.details || {};
            let title = ev.activity_label || "Device activity";
            let desc = ev.summary || ev.activity_label || "";
            let glyph = "○";
            if (ev.activity_type === "device_prepared") {
              title = "Device registered";
              glyph = "📱";
              if (d.transport) {
                desc = `${devDisplay} discovered through ${d.transport}${d.android ? ` (Android ${d.android})` : ""}.`;
              } else if (/^Discovered and registered/i.test(desc)) {
                desc = `${devDisplay} discovered and registered.`;
              }
            } else if (ev.activity_type === "app_updated") {
              title = "Application updated";
              glyph = "⊞";
            } else if (ev.activity_type === "setting_changed") {
              glyph = "⚙";
              if (d.persona_name) {
                title = "Test persona assigned";
                desc = `${d.persona_name} assigned to ${devDisplay}.`;
              } else if ("defaults" in d) {
                title = "Execution defaults updated";
                desc = `Updated default timeouts, evidence, or interruption settings for ${devDisplay}.`;
              }
            } else if (ev.activity_type === "device_reset") {
              title = "New profile period started (after phone reset)";
              glyph = "↺";
            } else if (ev.activity_type === "account_saved" || /account/i.test(desc)) {
              title = "Test account configured";
              glyph = "👤";
            } else if (/recipient/i.test(desc)) {
              title = "Recipient updated";
              glyph = "✉";
            }
            const stamp = ev.occurred_at ? formatPractitionerTimestamp(ev.occurred_at) : "";
            const techObj = {
              activity_type: ev.activity_type,
              actor: ev.actor || "system",
              source: ev.source || "manual",
              ...(ev.app_package ? { app_package: ev.app_package } : {}),
              ...(ev.run_id ? { run_id: ev.run_id } : {}),
              ...(ev.occurred_at ? { occurred_at: ev.occurred_at } : {}),
              ...(Object.keys(d).length ? { details: d } : {}),
            };
            return `<div class="ic-hist-item">` +
              `<span class="ic-hist-icon" aria-hidden="true">${glyph}</span>` +
              `<div class="ic-hist-title">${esc(title)}</div>` +
              `<div class="ic-hist-meta">${esc(stamp)}${ev.actor ? ` · ${esc(ev.actor)}` : ""}</div>` +
              `<div class="ic-hist-body">${esc(desc)}</div>` +
              `<details class="ic-hist-tech"><summary>Technical details</summary><pre>${esc(JSON.stringify(techObj, null, 2))}</pre></details>` +
            `</div>`;
          }).join("") + `</div>`
        : `<p class="ic-muted">No profile, inventory, account, recipient, or profile period events recorded yet.</p>`;

      panelHtml = `
        ${epochSelect}
        <div class="ic-dev-section-card">
          <div class="ic-dev-section-head">
            <div>
              <h3>Device history</h3>
              <div class="ic-muted" style="font-size:11.5px;">${esc(activeEp?.label || "Current lifecycle · Initial configuration")}</div>
            </div>
            <span class="ic-muted" style="font-size:11.5px;">${items.length} event${items.length === 1 ? "" : "s"}</span>
          </div>
          ${histRows}
        </div>`;
    }

    shell.innerHTML = `
      <div class="ic-dev-modal-head">
        <div class="ic-dev-head-id">
          <span class="ic-dev-plat-box">${platformLogo(platName, 26)}</span>
          <div class="ic-dev-head-copy">
            <div class="ic-dev-head-title-row">
              <h2 id="dev-modal-title">${esc(phoneDisplayName({...dev, alias: ov.alias || dev.alias}, state.devices))}</h2>
              ${connPill}
              <span class="ic-dev-badge">Profile rev ${Number(ws.profile_revision || 1)}</span>
              <span id="dev-modal-dirty-pill" class="ic-dev-dirty-pill"${devModal.dirty ? "" : " hidden"}>Unsaved changes</span>
            </div>
            <div class="ic-dev-head-sub" style="display:inline-flex;align-items:center;gap:5px;">${platformLogo(platName, 13)}<span>${esc(mfgLine)}</span></div>
          </div>
        </div>
        <button type="button" class="ic-dialog-x" data-dev-close aria-label="Close">×</button>
      </div>
      ${discardAlert}${deleteConfirmAlert}${conflictAlert}${recAlert}
      <div class="ic-dev-modal-body">
        <nav class="ic-dev-rail" role="tablist" aria-label="Device configuration sections">${railHtml}</nav>
        <div class="ic-dev-panel" role="tabpanel">${panelHtml}</div>
      </div>
      <div class="ic-dev-modal-foot">
        <span id="dev-modal-foot-note" class="ic-muted">${devModal.dirty ? "Overview & defaults have unsaved changes" : (ws.is_historical_epoch ? "Viewing past profile period · Accounts & recipients save immediately" : "Accounts & recipients save immediately · Overview & defaults saved")}</span>
        <div style="display:flex;gap:8px;align-items:center;">
          <button type="button" class="ic-btn-xs" data-dev-record-obs style="border-color:var(--puma-warn-border,#DF9A4E);color:var(--puma-warn,#8A4F08);background:var(--puma-warn-soft,#FEF4E2);">Record observation</button>
          <button type="button" class="ic-pill" data-dev-close>Close</button>
          <button type="button" id="dev-save-profile-btn" class="ic-pill ic-pill-run"${devModal.dirty ? "" : " disabled"}>Save overview &amp; defaults</button>
        </div>
      </div>`;
    shell.querySelector("[data-dev-record-obs]")?.addEventListener("click", () => {
      void import("/modules/observer-panel.js").then(({ openRecordObservationModal }) => {
        openRecordObservationModal({
          deviceId: dev.id || "",
          deviceAlias: ov.alias || dev.alias || "",
          scenarioRunId: "",
          devices: state?.devices || [],
          token: state?.config?.token || "",
        });
      });
    });
  }

  function renderPersonasModalContent(shell) {
    const personas = devModal.personas || [];
    const editing = devModal.editingPersonaId ? personas.find((p) => p.id === devModal.editingPersonaId) : null;
    if (!devModal.personaHandlesDraft.length && editing?.handles) {
      devModal.personaHandlesDraft = Object.entries(editing.handles).map(([pkg, val]) => {
        if (typeof val === "string") return { pkg, login_identifier: val, display_name: "" };
        return { pkg, login_identifier: val?.login_identifier || val?.handle || "", display_name: val?.display_name || "" };
      });
    }
    const personaPkgSeen = new Set();
    const personaPkgOpts = [];
    for (const aid of (state.appIds || [])) {
      const a = state.apps?.[aid];
      if (a?.package && !personaPkgSeen.has(a.package)) {
        personaPkgSeen.add(a.package);
        personaPkgOpts.push(`<option value="${esc(a.package)}">${esc(inventoryAppName(a))}</option>`);
      }
    }
    const personaPkgDatalist = `<datalist id="persona-pkg-list">${personaPkgOpts.join("")}</datalist>`;
    const handleRowsHtml = (devModal.personaHandlesDraft || []).map((h, idx) =>
      `<div class="ic-field-row" style="grid-template-columns:1fr 1fr 1fr auto;align-items:end;margin-bottom:6px;" data-per-handle-row="${idx}">` +
        `<div class="ic-field" style="margin:0;"><label>App / package</label><input type="text" list="persona-pkg-list" data-ph-pkg="${idx}" value="${esc(h.pkg)}" placeholder="com.whatsapp or whatsapp"></div>` +
        `<div class="ic-field" style="margin:0;"><label>Identifier / handle</label><input type="text" data-ph-login="${idx}" value="${esc(h.login_identifier)}" placeholder="+31600000001"></div>` +
        `<div class="ic-field" style="margin:0;"><label>Display name</label><input type="text" data-ph-disp="${idx}" value="${esc(h.display_name)}" placeholder="Alice"></div>` +
        `<button type="button" class="ic-btn-xs ic-pill-danger" data-ph-remove="${idx}" aria-label="Remove handle">×</button>` +
      `</div>`
    ).join("");

    const devOpts = `<option value="">None (reusable across any device)</option>` +
      (state.devices || []).map((d) =>
        `<option value="${esc(d.id)}"${d.id === (editing?.default_device_id || "") ? " selected" : ""}>${esc(phoneDisplayName(d, state.devices))}</option>`
      ).join("");

    const listHtml = personas.length
      ? personas.map((p) => {
          const handleSummary = Object.entries(p.handles || {}).map(([k, v]) =>
            `${k}: ${typeof v === "string" ? v : (v.display_name || v.login_identifier || "")}`
          ).join(" · ");
          const defDev = p.default_device_id ? (state.devices || []).find((d) => d.id === p.default_device_id) : null;
          return `<div class="ic-dev-item-row">` +
            `<div class="ic-dev-item-main">` +
              `<span class="ic-dev-avatar" aria-hidden="true">${esc((p.name?.[0] || "P").toUpperCase())}</span>` +
              `<div style="min-width:0;">` +
                `<div><strong>${esc(p.name)}</strong>${p.default_device_alias ? ` <span class="ic-dev-badge" style="display:inline-flex;align-items:center;gap:4px;">${defDev ? platformLogo(defDev.platform || "android", 12) : ""}${esc(p.default_device_alias)}</span>` : ""}</div>` +
                `${p.notes ? `<div class="ic-muted">${esc(p.notes)}</div>` : ""}` +
                `${handleSummary ? `<div class="ic-muted">Handles: <code>${esc(handleSummary)}</code></div>` : ""}` +
              `</div>` +
            `</div>` +
            `<div class="ic-dev-item-actions">` +
              `<button type="button" class="ic-btn-xs" data-per-edit="${esc(p.id)}">Edit</button>` +
              `<button type="button" class="ic-btn-xs ic-pill-danger" data-per-delete="${esc(p.id)}">Delete</button>` +
            `</div>` +
          `</div>`;
        }).join("")
      : `<p class="ic-muted">No synthetic test personas created yet (e.g. Alice, Bob, Charlie).</p>`;

    const perDeleteAlert = devModal.pendingDelete?.kind === "persona"
      ? `<div id="dev-delete-confirm-bar" class="ic-dev-inline-alert ic-dev-inline-alert-warn" role="alert">` +
          `<span><strong>Delete persona '${esc(devModal.pendingDelete.label)}'?</strong> Removes this synthetic identity from device profiles; historical execution records and captured evidence remain intact.</span>` +
          `<div style="display:flex;gap:6px;flex-wrap:wrap;">` +
            `<button type="button" class="ic-btn-xs" data-dev-del-cancel>Cancel</button>` +
            `<button type="button" class="ic-btn-xs ic-pill-danger" data-dev-del-confirm>Confirm delete</button>` +
          `</div>` +
        `</div>`
      : "";

    shell.innerHTML = `
      <div class="ic-dev-modal-head">
        <div class="ic-dev-head-id">
          <div class="ic-dev-head-copy">
            <div class="ic-dev-head-title-row">
              <h2 id="dev-modal-title">Test personas</h2>
              <span class="ic-dev-badge">${personas.length} configured</span>
            </div>
            <div class="ic-dev-head-sub">Reusable synthetic identities (Alice, Bob, Charlie) with optional non-secret per-app handles.</div>
          </div>
        </div>
        <div style="display:flex;gap:6px;align-items:center;">
          ${devModal.returnDeviceId ? `<button type="button" class="ic-btn-xs" data-per-back-device>← Back to device</button>` : ""}
          <button type="button" class="ic-dialog-x" data-dev-close aria-label="Close">×</button>
        </div>
      </div>
      ${perDeleteAlert}
      <div class="ic-dev-panel" style="max-height:72vh;">
        <div class="ic-dev-section-card">
          <div class="ic-dev-section-head"><h3>Configured personas</h3></div>
          ${listHtml}
        </div>
        <form id="dev-persona-form" class="ic-dev-section-card">
          <div class="ic-dev-section-head">
            <h3>${editing ? `Edit persona — ${esc(editing.name)}` : "+ Create test persona"}</h3>
            ${editing ? `<button type="button" class="ic-btn-xs" data-per-cancel-edit>New persona</button>` : ""}
          </div>
          <input type="hidden" name="persona_id" value="${esc(editing?.id || "")}">
          <input type="hidden" name="persona_ver" value="${esc(editing?.version ?? "")}">
          <div class="ic-field-row">
            <div class="ic-field">
              <label for="per-form-name">Persona name *</label>
              <input id="per-form-name" name="name" type="text" maxlength="80" placeholder="e.g. Alice" value="${esc(editing?.name || "")}">
            </div>
            <div class="ic-field">
              <label for="per-form-dev">Default device</label>
              <select id="per-form-dev" name="default_device_id">${devOpts}</select>
            </div>
          </div>
          <div class="ic-field">
            <label for="per-form-notes">Notes</label>
            <textarea id="per-form-notes" name="notes" rows="2" maxlength="1200" placeholder="Synthetic test persona description…">${esc(editing?.notes || "")}</textarea>
          </div>
          <div class="ic-field">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
              <label>Per-app handles (non-secret identifiers only)</label>
              <button type="button" class="ic-btn-xs" data-ph-add>+ Add handle</button>
            </div>
            <div id="per-handles-wrap">${handleRowsHtml || `<div class="ic-muted">No per-app handles added.</div>`}</div>
            ${personaPkgDatalist}
          </div>
          <div class="ic-dialog-actions">
            <button type="submit" class="ic-pill ic-pill-run">${editing ? "Update persona" : "Save persona"}</button>
          </div>
        </form>
      </div>
      <div class="ic-dev-modal-foot">
        <span class="ic-muted">Personas never store passwords, PINs, OTPs, or tokens.</span>
        <button type="button" class="ic-pill" data-dev-close>Close</button>
      </div>`;
  }

  return renderDeviceConfigModal;
}
