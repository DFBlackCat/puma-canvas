import { icon } from "./icons.js";
import {
  $, $$, state, blankDraft, esc, num, formatBytes, newIdempotencyKey,
  showNotice, api, refreshData, openDialog, popDialog, renderStatusStrip, actionBtn,
} from "./components.js";
import {
  overviewView, devicesView,
  showRegisterDeviceModal, showLogActivityModal, showCorrectionModal,
  showNewEpochModal, showEditConfigModal, showAccountModal,
  showContactModal, showReconcileModal, showAttachEvidenceModal,
} from "./views-devices.js";
import {
  templatesView, runsView, catalogueView,
  showRunModal, showCatalogueAppModal, showRevisionsModal,
} from "./views-automation.js";

const PAGE_TITLES = {
  overview: "Overview",
  devices: "Devices",
  templates: "Templates",
  runs: "Runs",
  catalogue: "Catalogue",
};

const ROUTE_LIST = ["overview", "devices", "templates", "runs", "catalogue"];
let timerBusy = false;
let dragIndex = null;

function renderCommandBar() {
  const isPreview = Boolean(state.config?.preview);
  const commandsByPage = {
    overview: [
      { label: "Register device", action: "open-register-device", primary: true },
      { label: "Discover ADB", action: "discover", disabled: isPreview },
      { label: "Check Appium", action: "appium" },
      { label: "Import research history", action: "import-history" },
    ],
    devices: [
      { label: "Log activity", action: "open-log-activity", value: state.deviceId, primary: true, disabled: !state.deviceId },
      { label: "Register device", action: "open-register-device" },
      { label: "Discover ADB", action: "discover", disabled: isPreview },
      { label: "New lifecycle / Reset", action: "open-new-epoch", value: state.deviceId, disabled: !state.deviceId },
      { label: "Verify evidence", action: "verify-device-evidence", value: state.deviceId, disabled: !state.deviceId },
    ],
    templates: [
      { label: "New template", action: "new-template", primary: true },
      { label: "+ Manual checkpoint", action: "add-checkpoint", disabled: state.draft?.kind === "fixture" },
      { label: "Go to Runs", action: "go-runs" },
    ],
    runs: [
      { label: "Refresh queue", action: "refresh-runs", primary: true },
      { label: "Check Appium", action: "appium" },
      { label: "Import results", action: "open-import" },
    ],
    catalogue: [
      { label: "Reload catalogue", action: "refresh-catalogue" },
      { label: "Build template", action: "new-template" },
    ],
  };
  const cmds = commandsByPage[state.page] || [];
  $("#command-bar").innerHTML = cmds.map((c) =>
    `<button type="button" class="pf-cmd-btn${c.primary ? " pf-cmd-primary" : ""}" ` +
    `data-action="${esc(c.action)}" data-value="${esc(c.value || "")}"${c.disabled ? " disabled" : ""}>${esc(c.label)}</button>`
  ).join("");
}

function render() {
  const page = state.page;
  $("#crumb").textContent = PAGE_TITLES[page] || "Overview";
  $$("#nav a").forEach((link) => {
    if (link.dataset.route === page) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  });
  renderCommandBar();
  const viewHtml = ({
    overview: overviewView,
    devices: devicesView,
    templates: templatesView,
    runs: runsView,
    catalogue: catalogueView,
  }[page] || overviewView)();

  const previewBar = state.config?.preview
    ? `<div class="pf-preview-banner" role="region" aria-label="Preview environment notice">` +
      `<span>PREVIEW MODE — Isolated synthetic database; live device execution &amp; ADB discovery disabled server-side.</span>` +
      `<span>DB: <code>${esc(state.config.data_dir)}</code></span></div>`
    : "";

  $("#content").innerHTML = previewBar + viewHtml;
  renderStatusStrip();
}

async function selectDevice(deviceId, epochId = "") {
  state.deviceId = deviceId;
  state.deviceEpochId = epochId;
  state.historyFilter.epoch_id = epochId;
  state.historyFilter.offset = 0;
  if (!deviceId) {
    state.workspace = null;
    state.historyPage = null;
    render();
    return;
  }
  const qs = epochId ? `?epoch_id=${encodeURIComponent(epochId)}` : "";
  state.workspace = await api(`devices/${encodeURIComponent(deviceId)}${qs}`);
  state.historyFilter.epoch_id = state.workspace.selected_epoch_id;
  state.historyPage = state.workspace.history;
  render();
}

async function reloadHistoryPage() {
  if (!state.deviceId) return;
  const hf = state.historyFilter;
  const params = new URLSearchParams({
    epoch_id: hf.epoch_id || "",
    activity_type: hf.activity_type || "",
    source: hf.source || "",
    q: hf.q || "",
    limit: String(hf.limit),
    offset: String(hf.offset),
  });
  state.historyPage = await api(`devices/${encodeURIComponent(state.deviceId)}/activities?${params.toString()}`);
  render();
}

async function refreshBatchPreflight(rowIdx) {
  const row = state.batch[rowIdx];
  if (!row || !row.device_id || !row.key) return;
  const [tplId, rev] = row.key.split("/");
  const pf = await api(`preflight?device_id=${encodeURIComponent(row.device_id)}&template_id=${encodeURIComponent(tplId)}&revision=${encodeURIComponent(rev)}`);
  state.batchPreflight[`${row.device_id}|${row.key}`] = pf;
  render();
}

async function refreshAllBatchPreflight() {
  await Promise.all(state.batch.map((_, i) => refreshBatchPreflight(i)));
}

function readFileAsBase64(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const res = String(reader.result || "");
      const idx = res.indexOf(",");
      resolve(idx >= 0 ? res.slice(idx + 1) : res);
    };
    reader.onerror = () => reject(new Error("Could not read attachment file."));
    reader.readAsDataURL(file);
  });
}

function showImportModal() {
  openDialog("Import run results", `
    <form id="import-form">
      <label class="pf-field"><span class="pf-field-label">Local folder, results.json, or events.jsonl path *</span>
        <input name="path" required placeholder="${esc((state.config?.default_import || "") + "\\firefox")}"></label>
      <label class="pf-field"><span class="pf-field-label">App ID override (optional)</span>
        <input name="app_id" list="app-ids" placeholder="Auto-detect"></label>
      <div class="pf-actions">
        <button type="submit" class="pf-btn pf-btn-primary">Import path</button>
        ${actionBtn("Import research history", "import-history", "")}
      </div>
      <div id="import-outcome" aria-live="polite"></div>
    </form>
  `);
}

function showExportModal() {
  const devBtns = state.devices.map((d) =>
    `<div class="pf-actions">` +
    `<strong>${esc(d.asset_tag || d.id.slice(0, 6))} — ${esc(d.alias)}</strong>` +
    `<a class="pf-btn pf-btn-sm" href="/api/export/device/${encodeURIComponent(d.id)}.xlsx">Passport Excel (.xlsx)</a>` +
    `<a class="pf-btn pf-btn-sm" href="/api/export/device/${encodeURIComponent(d.id)}.json">JSON Manifest</a>` +
    `</div>`
  ).join("");
  openDialog("Export ground truth & device passports", `
    <p class="pf-note">All exports exclude passwords, PINs, OTPs, tokens, and secrets, and preserve expected vs observed separation.</p>
    <div class="pf-actions">
      <a class="pf-btn pf-btn-primary" href="/api/export.xlsx">Export All Runs (.xlsx)</a>
    </div>
    <h3>Device passports</h3>
    ${devBtns || `<p class="pf-empty">No registered devices yet.</p>`}
  `);
}

function showSettingsHelpModal() {
  const isComf = document.body.classList.contains("pf-comfortable");
  const fxRows = state.fixtures.map((f) =>
    `<tr><td><strong>${esc(f.name)}</strong><div><small class="mono">${esc(f.file_path)}</small></div></td>` +
    `<td><small class="mono">${esc(f.sha256.slice(0, 16))}…</small></td>` +
    `<td>${f.available ? "Available" : "Missing"}</td></tr>`
  ).join("");

  openDialog("Settings, Fixtures & Practitioner Guide", `
    <h3>Display &amp; interaction settings</h3>
    <div class="pf-actions">
      ${actionBtn(isComf ? "Switch to Compact rows (30px)" : "Switch to Comfortable rows (38px)", "toggle-density", "")}
      ${actionBtn(state.shortcutsEnabled ? "Disable Alt+1..5 shortcuts" : "Enable Alt+1..5 shortcuts", "toggle-shortcuts", "")}
    </div>
    <p class="pf-muted">Browser keys F1–F5 are never intercepted. Escape closes dialogs. Tab navigates controls.</p>
    <h3>Quick ground-truth workflow</h3>
    <ol>
      <li><strong>Devices:</strong> Register or discover a test handset. Check observed vs manual configuration and active lifecycle epoch.</li>
      <li><strong>Accounts &amp; Contacts:</strong> Record primary/app test accounts (vault refs only) and exact recipient display names.</li>
      <li><strong>Manual activities:</strong> Click <em>Log activity</em> on any device to record manual setup, unsupported apps, or backdated steps.</li>
      <li><strong>Templates &amp; Runs:</strong> Assemble verified PUMA actions, resolve preflight gates, run sequentially, and separately verify step observations.</li>
    </ol>
    <h3>Reusable test fixtures</h3>
    <form id="fixture-form" class="pf-toolbar">
      <label class="pf-field"><span class="pf-field-label">Fixture name *</span><input name="name" required maxlength="90"></label>
      <label class="pf-field"><span class="pf-field-label">Local file path *</span><input name="file_path" required></label>
      <button type="submit" class="pf-btn pf-btn-sm pf-btn-primary">Register fixture</button>
    </form>
    ${fxRows ? `<div class="pf-scroll"><table class="pf-table"><thead><tr><th>Fixture</th><th>SHA-256</th><th>Status</th></tr></thead><tbody>${fxRows}</tbody></table></div>` : `<p class="pf-muted">No registered fixtures.</p>`}
  `);
}

async function handleAction(btn) {
  const { action: name, value } = btn.dataset;
  if (name === "open-register-device") showRegisterDeviceModal();
  else if (name === "open-log-activity") showLogActivityModal(value || state.deviceId);
  else if (name === "open-log-activity-pkg") {
    const [devId, pkg] = value.split("|");
    showLogActivityModal(devId, pkg);
  } else if (name === "open-correct-activity") showCorrectionModal(value);
  else if (name === "open-new-epoch") showNewEpochModal(value || state.deviceId);
  else if (name === "open-edit-config") showEditConfigModal(value || state.deviceId);
  else if (name === "open-add-account") showAccountModal(value || state.deviceId);
  else if (name === "open-edit-account") {
    const acct = state.workspace?.accounts?.find((a) => a.id === value);
    if (acct) showAccountModal(state.deviceId, acct);
  } else if (name === "open-add-contact") showContactModal(value);
  else if (name === "open-attach-evidence") showAttachEvidenceModal(value || state.deviceId);
  else if (name === "open-reconcile") await showReconcileModal(value);
  else if (name === "open-import") showImportModal();
  else if (name === "open-run") await showRunModal(value);
  else if (name === "open-catalogue-app") showCatalogueAppModal(value);
  else if (name === "show-revisions") await showRevisionsModal(value);
  else if (name === "open-device") {
    if ($("#dialog").open) $("#dialog").close();
    state.deviceTab = "summary";
    location.hash = "devices";
    await selectDevice(value);
  } else if (name === "select-device") {
    state.deviceTab = state.deviceTab || "summary";
    await selectDevice(value);
  } else if (name === "select-epoch") {
    await selectDevice(state.deviceId, value);
  } else if (name === "device-tab") {
    state.deviceTab = value;
    render();
    $(`#tab-${value}`)?.focus();
  } else if (name === "dev-page") {
    state.deviceFilter.page = Number(value);
    render();
  } else if (name === "hist-page") {
    state.historyFilter.offset = Number(value);
    await reloadHistoryPage();
  } else if (name === "go-devices-filter") {
    state.deviceFilter.status = value || "all";
    state.deviceFilter.page = 0;
    location.hash = "devices";
  } else if (name === "go-runs") {
    location.hash = "runs";
  } else if (name === "go-runs-review") {
    state.runFilter.outcome = "REVIEW";
    location.hash = "runs";
  } else if (name === "refresh-overview") {
    await refreshData("overview", "devices", "jobs", "runs");
    render();
    showNotice("Overview refreshed.");
  } else if (name === "refresh-device") {
    await refreshData("devices", "runs", "jobs");
    await selectDevice(value || state.deviceId, state.deviceEpochId);
    showNotice("Device biography refreshed.");
  } else if (name === "refresh-runs") {
    await refreshData("runs", "jobs", "devices");
    render();
    showNotice("Runs & queue refreshed.");
  } else if (name === "refresh-catalogue") {
    await refreshData("catalogue", "apps");
    render();
    showNotice("Catalogue reloaded.");
  } else if (name === "discover") {
    state.devices = await api("discover", {});
    await refreshData("overview", "reconciliations");
    if (state.deviceId) await selectDevice(state.deviceId);
    else if (state.devices[0]) await selectDevice(state.devices[0].id);
    else render();
    const online = state.devices.filter((d) => d.state === "device").length;
    showNotice(`${num(online)} connected Android device(s) discovered.`);
  } else if (name === "appium") {
    state.appium = await api("appium");
    if (state.overview) state.overview.appium = state.appium;
    if (state.deviceId) await selectDevice(state.deviceId, state.deviceEpochId);
    else render();
    showNotice(state.appium.ready ? "Appium is ready." : "Appium is not ready.");
  } else if (name === "import-history") {
    const res = await api("import-history", {});
    await refreshData("runs", "overview");
    if (state.deviceId) await selectDevice(state.deviceId, state.deviceEpochId);
    else render();
    showNotice(`${num(res.runs.length)} historical run folder(s) processed.`);
  } else if (name === "confirm-login") {
    await api(`accounts/${encodeURIComponent(value)}/confirm`, {});
    await selectDevice(state.deviceId, state.deviceEpochId);
    showNotice("Account login confirmed for current lifecycle epoch.");
  } else if (name === "confirm-login-preflight") {
    const [acctId, devId, key] = value.split("|");
    await api(`accounts/${encodeURIComponent(acctId)}/confirm`, {});
    const rowIdx = state.batch.findIndex((r) => r.device_id === devId && r.key === key);
    if (rowIdx >= 0) await refreshBatchPreflight(rowIdx);
    showNotice("Account login confirmed; readiness updated.");
  } else if (name === "delete-contact") {
    await api(`contacts/${encodeURIComponent(value)}/delete`, {});
    await selectDevice(state.deviceId, state.deviceEpochId);
    showNotice("Contact relationship removed.");
  } else if (name === "verify-device-evidence") {
    const res = await api("evidence/verify", { device_id: value });
    await refreshData("overview");
    await selectDevice(value, state.deviceEpochId);
    showNotice(`Integrity check: ${res.verified} verified, ${res.missing} missing, ${res.hash_mismatch} mismatched.`);
  } else if (name === "verify-run-evidence") {
    const res = await api("evidence/verify", { run_id: value });
    await showRunModal(value);
    showNotice(`Run evidence: ${res.verified} verified, ${res.missing} missing, ${res.hash_mismatch} mismatched.`);
  } else if (name === "preview-evidence" || name === "preview-run-capture") {
    const url = name === "preview-evidence" ? `/api/evidence-preview/${encodeURIComponent(value)}` : `/api/capture/${value}`;
    const box = $(name === "preview-evidence" ? "#evd-preview-box" : "#capture-preview");
    const resp = await fetch(url);
    if (!resp.ok) throw new Error((await resp.json()).error || "Preview unavailable.");
    if (box.firstChild?.src) URL.revokeObjectURL(box.firstChild.src);
    const img = document.createElement("img");
    img.alt = "Evidence capture preview";
    img.src = URL.createObjectURL(await resp.blob());
    box.replaceChildren(img);
    box.hidden = false;
  } else if (name === "run-for-device") {
    state.batch = [{ device_id: value, key: state.templates[0] ? `${state.templates[0].id}/${state.templates[0].revision}` : "" }];
    state.batchConfirmed = false;
    state.batchIdempotencyKey = newIdempotencyKey();
    location.hash = "runs";
    await refreshAllBatchPreflight();
  } else if (name === "regression") {
    const [devId, appId] = value.split("/");
    const matchingTpl = state.templates.find((t) => t.app_id === appId);
    state.regression = { app_id: appId, app: state.apps.find((a) => a.id === appId)?.name || appId };
    state.batch = [{ device_id: devId, key: matchingTpl ? `${matchingTpl.id}/${matchingTpl.revision}` : "" }];
    state.batchConfirmed = false;
    state.batchIdempotencyKey = newIdempotencyKey();
    location.hash = "runs";
    await refreshAllBatchPreflight();
  } else if (name === "clear-regression") {
    state.regression = null;
    render();
  } else if (name === "build-app") {
    if ($("#dialog").open) $("#dialog").close();
    state.draft = { ...blankDraft(), app_id: value };
    state.draftDirty = true;
    location.hash = "templates";
  } else if (name === "new-template") {
    state.draft = blankDraft();
    state.draftDirty = false;
    state.previewBindings = null;
    if (state.page !== "templates") location.hash = "templates";
    else render();
  } else if (name === "new-fixture-template") {
    state.draft = { name: "", steps: [], kind: "fixture", app_id: "firefox" };
    state.draftDirty = true;
    render();
  } else if (name === "edit-template") {
    const tpl = state.templates.find((t) => t.id === value);
    if (tpl) {
      state.draft = structuredClone(tpl);
      state.draftDirty = false;
      state.previewBindings = null;
      render();
    }
  } else if (name === "clone-template") {
    const [tid, rev] = value.split("/");
    const cloned = await api(`templates/${encodeURIComponent(tid)}/clone`, { revision: Number(rev) });
    await refreshData("templates");
    state.draft = structuredClone(cloned);
    state.draftDirty = false;
    if ($("#dialog").open) $("#dialog").close();
    location.hash = "templates";
    render();
    showNotice(`Cloned template '${cloned.name}'.`);
  } else if (name === "launch-template") {
    const tpl = state.templates.find((t) => t.id === value);
    if (tpl) {
      state.batch = [{ device_id: state.deviceId || state.devices[0]?.id || "", key: `${tpl.id}/${tpl.revision}` }];
      state.batchConfirmed = false;
      state.batchIdempotencyKey = newIdempotencyKey();
      location.hash = "runs";
      await refreshAllBatchPreflight();
    }
  } else if (name === "add-checkpoint") {
    if (state.draft.steps.length < 40) {
      state.draft.steps.push({
        kind: "manual_checkpoint", action: "manual_checkpoint", label: "Manual checkpoint",
        inputs: { instruction: "" }, expected: "", check: "manual", target: "", screenshot: false,
      });
      state.draftDirty = true;
      render();
    }
  } else if (name === "insert-var") {
    const [idxStr, fieldName, tokenStr] = value.split("|");
    const step = state.draft.steps[Number(idxStr)];
    if (step) {
      step.inputs[fieldName] = (step.inputs[fieldName] || "") + tokenStr;
      state.draftDirty = true;
      render();
    }
  } else if (name === "resolve-preview") {
    const devId = $("#preview-device-select")?.value || state.previewDeviceId;
    if (!devId) throw new Error("Choose a target device for binding preview.");
    state.previewDeviceId = devId;
    state.previewBindings = await api("templates/preview-bindings", {
      template_id: state.draft.id, revision: state.draft.revision, device_id: devId,
    });
    render();
  } else if (name === "all-steps") {
    state.draft.steps = state.config.cases.map((c) => c.id);
    state.draftDirty = true;
    render();
  } else if (name === "clear-steps") {
    state.draft.steps = [];
    state.draftDirty = true;
    render();
  } else if (["step-up", "step-down", "step-remove", "step-dup"].includes(name)) {
    const steps = state.draft.steps;
    const idx = state.draft.kind === "fixture" ? steps.indexOf(value) : Number(value);
    if (idx >= 0 && idx < steps.length) {
      if (name === "step-remove") steps.splice(idx, 1);
      else if (name === "step-dup" && steps.length < 40) steps.splice(idx + 1, 0, structuredClone(steps[idx]));
      else if (name === "step-up" && idx > 0) [steps[idx], steps[idx - 1]] = [steps[idx - 1], steps[idx]];
      else if (name === "step-down" && idx + 1 < steps.length) [steps[idx], steps[idx + 1]] = [steps[idx + 1], steps[idx]];
      state.draftDirty = true;
      render();
    }
  } else if (name === "add-assignment" && state.batch.length < 24) {
    state.batch.push({ device_id: "", key: "" });
    state.batchConfirmed = false;
    state.batchIdempotencyKey = newIdempotencyKey();
    render();
  } else if (name === "remove-assignment" && state.batch.length > 1) {
    state.batch.splice(Number(value), 1);
    state.batchConfirmed = false;
    state.batchIdempotencyKey = newIdempotencyKey();
    render();
  } else if (name === "cancel-job") {
    const res = await api(`jobs/${encodeURIComponent(value)}/cancel`, {});
    await refreshData("jobs", "overview");
    render();
    showNotice(res.state === "CANCEL_REQUESTED" ? "Cancel requested; awaiting runner cleanup." : "Queued job cancelled.");
  } else if (name === "retry-run") {
    const res = await api(`runs/${encodeURIComponent(value)}/retry`, {
      confirmed: true, idempotency_key: newIdempotencyKey(),
    });
    await refreshData("jobs", "overview");
    render();
    showNotice(`Queued retry attempt (${res.id.slice(0, 8)}).`);
  } else if (name === "console") {
    state.consoleJob = value;
    const res = await api(`console/${encodeURIComponent(value)}`);
    openDialog("Runner console", `<p class="pf-muted">Auto-refreshes while open</p><pre id="console-text">${esc(res.console || "No console output yet.")}</pre>`);
  } else if (name === "export-selected-runs") {
    const resp = await fetch("/api/export/runs.xlsx", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-PUMA-Token": state.config.token },
      body: JSON.stringify({ run_ids: Array.from(state.runFilter.selectedIds) }),
    });
    if (!resp.ok) throw new Error((await resp.json()).error || "Export failed.");
    const url = URL.createObjectURL(await resp.blob());
    const a = document.createElement("a");
    a.href = url;
    a.download = "PUMA-selected-runs.xlsx";
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  } else if (name === "toggle-density") {
    const comf = document.body.classList.toggle("pf-comfortable");
    localStorage.setItem("puma-density", comf ? "comfortable" : "compact");
    showSettingsHelpModal();
  } else if (name === "toggle-shortcuts") {
    state.shortcutsEnabled = !state.shortcutsEnabled;
    localStorage.setItem("puma-shortcuts", state.shortcutsEnabled ? "1" : "0");
    showSettingsHelpModal();
  }
}

async function handleForm(form) {
  const fd = new FormData(form);
  if (form.id === "register-device-form") {
    const ws = await api("devices", Object.fromEntries(fd));
    await refreshData("devices", "overview");
    $("#dialog").close();
    state.deviceTab = "summary";
    location.hash = "devices";
    await selectDevice(ws.device.id);
    showNotice(`Registered device ${ws.device.asset_tag} (${ws.device.alias}).`);
  } else if (form.id === "log-activity-form") {
    const devId = form.dataset.device;
    const payload = {
      activity_type: fd.get("activity_type"),
      app_package: fd.get("app_package"),
      occurred_at: fd.get("occurred_at"),
      summary: fd.get("summary"),
      actor: fd.get("actor"),
      account_id: fd.get("account_id"),
      other_device_id: fd.get("other_device_id"),
      expected_result: fd.get("expected_result"),
      observed_result: fd.get("observed_result"),
      epoch_id: state.workspace?.selected_epoch_id || "",
    };
    const file = fd.get("attachment_file");
    if (file && file.size > 0) {
      payload.attachment = { filename: file.name, content_base64: await readFileAsBase64(file) };
    }
    await api(`devices/${encodeURIComponent(devId)}/activities`, payload);
    $("#dialog").close();
    await refreshData("devices", "overview");
    await selectDevice(devId, state.deviceEpochId);
    showNotice("Activity recorded in device biography.");
  } else if (form.id === "correct-activity-form") {
    await api(`activities/${encodeURIComponent(form.dataset.event)}/correct`, Object.fromEntries(fd));
    $("#dialog").close();
    await selectDevice(state.deviceId, state.deviceEpochId);
    showNotice("Appended correction record while preserving original event.");
  } else if (form.id === "new-epoch-form") {
    const devId = form.dataset.device;
    const ws = await api(`devices/${encodeURIComponent(devId)}/epochs`, Object.fromEntries(fd));
    $("#dialog").close();
    await refreshData("devices", "overview");
    await selectDevice(devId, ws.active_epoch_id);
    showNotice(`Started Lifecycle ${ws.epochs[0]?.epoch_number}.`);
  } else if (form.id === "edit-config-form") {
    const devId = form.dataset.device;
    const payload = { ...Object.fromEntries(fd), expected_version: Number(form.dataset.version), epoch_id: state.deviceEpochId };
    try {
      await api(`devices/${encodeURIComponent(devId)}/update`, payload);
      $("#dialog").close();
      await refreshData("devices", "overview");
      await selectDevice(devId, state.deviceEpochId);
      showNotice("Device configuration updated.");
    } catch (err) {
      if (err.status === 409) {
        showEditConfigModal(devId, err.current);
        return;
      }
      throw err;
    }
  } else if (form.id === "account-form") {
    const devId = form.dataset.device;
    const acctId = form.dataset.account;
    const payload = {
      ...Object.fromEntries(fd),
      id: acctId || undefined,
      device_id: devId,
      epoch_id: state.deviceEpochId || state.workspace?.active_epoch_id,
      expected_version: acctId ? Number(form.dataset.version) : undefined,
    };
    try {
      await api("accounts", payload);
      $("#dialog").close();
      await refreshData("devices");
      await selectDevice(devId, state.deviceEpochId);
      showNotice("Account record saved.");
    } catch (err) {
      if (err.status === 409) {
        showAccountModal(devId, payload, err.current);
        return;
      }
      throw err;
    }
  } else if (form.id === "contact-form") {
    await api("contacts", { ...Object.fromEntries(fd), owner_account_id: form.dataset.owner });
    $("#dialog").close();
    await selectDevice(state.deviceId, state.deviceEpochId);
    showNotice("Test contact relationship saved.");
  } else if (form.id === "reconcile-form") {
    const res = await api(`reconciliations/${encodeURIComponent(form.dataset.rec)}/resolve`, Object.fromEntries(fd));
    $("#dialog").close();
    await refreshData("devices", "reconciliations", "overview");
    if (res.device_id) await selectDevice(res.device_id);
    else render();
    showNotice("Identity reconciliation resolved.");
  } else if (form.id === "attach-evidence-form") {
    const devId = form.dataset.device;
    const file = fd.get("attachment_file");
    if (!file || file.size === 0) throw new Error("Choose a file to attach.");
    await api(`devices/${encodeURIComponent(devId)}/evidence`, {
      epoch_id: state.deviceEpochId || state.workspace?.active_epoch_id,
      attachment: {
        filename: file.name,
        evidence_type: fd.get("evidence_type"),
        content_base64: await readFileAsBase64(file),
      },
    });
    $("#dialog").close();
    await selectDevice(devId, state.deviceEpochId);
    showNotice("Evidence hashed and attached.");
  } else if (form.id === "template-form") {
    const d = state.draft;
    try {
      const saved = await api("templates", {
        id: d.id, revision: d.revision, name: $("#template-name").value,
        steps: d.steps, app_id: d.app_id, kind: d.kind, session_inputs: d.session_inputs,
      });
      state.draft = structuredClone(saved);
      state.draftDirty = false;
      await refreshData("templates");
      render();
      showNotice(`Saved template revision ${num(saved.revision)}.`);
    } catch (err) {
      if (err.status === 409 && err.current) {
        showNotice(`Save conflict: template is now at revision ${err.current.revision}. Reloaded latest version comparison.`, true);
        return;
      }
      throw err;
    }
  } else if (form.id === "batch-form") {
    const assignments = state.batch.map((r) => {
      const [template_id, rev] = String(r.key || "").split("/");
      if (!template_id || !r.device_id) throw new Error("Choose both template and device on every row.");
      return { template_id, revision: Number(rev), device_id: r.device_id };
    });
    const idem = state.batchIdempotencyKey || newIdempotencyKey();
    state.batchIdempotencyKey = idem;
    const res = await api("batch", { assignments, confirmed: state.batchConfirmed, idempotency_key: idem });
    state.batch = [{ device_id: "", key: "" }];
    state.batchConfirmed = false;
    state.batchPreflight = {};
    state.batchIdempotencyKey = newIdempotencyKey();
    state.regression = null;
    await refreshData("jobs", "overview");
    render();
    showNotice(`Queued ${num(res.ids.length)} sequential run(s).`);
  } else if (form.classList.contains("verify-step-form")) {
    const runId = form.dataset.run;
    const stepId = form.dataset.step;
    await api(`runs/${encodeURIComponent(runId)}/verify-step`, {
      step_id: stepId,
      attempt_id: form.dataset.attempt,
      subject_sha256: form.dataset.subject,
      operator_verdict: fd.get("operator_verdict"),
      actor: fd.get("actor"),
      observed_note: fd.get("observed_note"),
    });
    await refreshData("runs", "overview");
    await showRunModal(runId);
    showNotice(`Saved operator verdict for ${stepId}.`);
  } else if (form.id === "link-run-form") {
    const runId = form.dataset.run;
    await api("link-run", { run_id: runId, device_id: fd.get("device_id"), reason: fd.get("reason") });
    await refreshData("runs", "devices");
    await showRunModal(runId);
    showNotice("Linked historical run to device asset.");
  } else if (form.id === "import-form") {
    const res = await api("import", { path: fd.get("path"), app_id: fd.get("app_id") });
    await refreshData("runs", "overview");
    render();
    const msg = `${num(res.runs.length)} run folder(s) imported.`;
    const out = $("#import-outcome");
    if (out) out.innerHTML = `<p>${esc(msg)}</p>` + (res.issues.length ? `<ul>${res.issues.map((i) => `<li>${esc(i)}</li>`).join("")}</ul>` : "");
    showNotice(msg, res.runs.length === 0);
  } else if (form.id === "fixture-form") {
    await api("fixtures", Object.fromEntries(fd));
    await refreshData("fixtures");
    showSettingsHelpModal();
    showNotice("Fixture registered with SHA-256.");
  }
}

async function guarded(btn, fn) {
  if (btn) btn.disabled = true;
  try {
    await fn();
  } catch (err) {
    showNotice(err.message || "Operation failed.", true);
  } finally {
    if (btn && document.contains(btn)) btn.disabled = false;
  }
}

// Event listeners
document.addEventListener("click", (event) => {
  const preset = event.target.closest("[data-preset-type]");
  if (preset) {
    const sel = $("#act-type-select");
    if (sel) sel.value = preset.dataset.presetType;
    return;
  }
  const btn = event.target.closest("[data-action]");
  if (btn) void guarded(btn, () => handleAction(btn));
});

document.addEventListener("submit", (event) => {
  const form = event.target;
  if (!form || !form.id && !form.classList.contains("verify-step-form")) return;
  event.preventDefault();
  void guarded(event.submitter, () => handleForm(form));
});

document.addEventListener("change", (event) => {
  const target = event.target;
  const { id, value } = target;
  if (id === "dev-status-filter") {
    state.deviceFilter.status = value;
    state.deviceFilter.page = 0;
    render();
  } else if (id === "device-epoch-select") {
    void selectDevice(state.deviceId, value);
  } else if (id === "device-app-filter") {
    state.deviceAppFilter.kind = value;
    render();
  } else if (id === "hist-type-filter") {
    state.historyFilter.activity_type = value;
    state.historyFilter.offset = 0;
    void reloadHistoryPage();
  } else if (id === "hist-source-filter") {
    state.historyFilter.source = value;
    state.historyFilter.offset = 0;
    void reloadHistoryPage();
  } else if (id === "run-app-filter") {
    state.runFilter.app = value;
    render();
  } else if (id === "run-outcome-filter") {
    state.runFilter.outcome = value;
    render();
  } else if (id === "cat-platform") {
    state.catalogueFilter.platform = value;
    render();
  } else if (id === "cat-category") {
    state.catalogueFilter.category = value;
    render();
  } else if (target.dataset.runSelect) {
    if (target.checked) state.runFilter.selectedIds.add(target.dataset.runSelect);
    else state.runFilter.selectedIds.delete(target.dataset.runSelect);
    render();
  } else if (target.dataset.batch) {
    const r = Number(target.dataset.row);
    state.batch[r][target.dataset.batch] = value;
    state.batchConfirmed = false;
    state.batchIdempotencyKey = newIdempotencyKey();
    void refreshBatchPreflight(r);
  } else if (target.form?.id === "batch-form" && target.name === "confirmed") {
    state.batchConfirmed = target.checked;
  } else if (id === "template-app") {
    state.draft.app_id = value;
    state.draft.session_inputs = {};
    state.draftDirty = true;
    render();
  } else if (id === "add-step" && value) {
    if (state.draft.kind === "fixture") state.draft.steps.push(value);
    else if (state.draft.steps.length < 40) {
      state.draft.steps.push({ action: value, inputs: {}, expected: "", check: "manual", target: "", screenshot: false });
    }
    state.draftDirty = true;
    render();
  } else if (target.dataset.session) {
    state.draft.session_inputs[target.dataset.session] = value;
    state.draftDirty = true;
    renderStatusStrip();
  } else if (target.dataset.index !== undefined && state.draft?.steps[Number(target.dataset.index)]) {
    const step = state.draft.steps[Number(target.dataset.index)];
    if (target.dataset.input) step.inputs[target.dataset.input] = value;
    if (target.dataset.step) {
      const k = target.dataset.step;
      if (k === "instruction") step.inputs.instruction = value;
      else step[k] = k === "screenshot" ? target.checked : value;
      if (k === "check") render();
    }
    state.draftDirty = true;
    renderStatusStrip();
  }
});

document.addEventListener("input", (event) => {
  const target = event.target;
  const { id, value } = target;
  if (id === "dev-search") {
    state.deviceFilter.q = value;
    state.deviceFilter.page = 0;
    render();
    $("#dev-search")?.focus();
    const inp = $("#dev-search");
    if (inp) inp.setSelectionRange(value.length, value.length);
  } else if (id === "device-app-search") {
    state.deviceAppFilter.q = value;
    render();
    const inp = $("#device-app-search");
    if (inp) { inp.focus(); inp.setSelectionRange(value.length, value.length); }
  } else if (id === "hist-search") {
    state.historyFilter.q = value;
    state.historyFilter.offset = 0;
    void reloadHistoryPage().then(() => {
      const inp = $("#hist-search");
      if (inp) { inp.focus(); inp.setSelectionRange(value.length, value.length); }
    });
  } else if (id === "cat-search") {
    state.catalogueFilter.q = value;
    render();
    const inp = $("#cat-search");
    if (inp) { inp.focus(); inp.setSelectionRange(value.length, value.length); }
  } else if (id === "template-name") {
    state.draft.name = value;
    state.draftDirty = true;
    renderStatusStrip();
  } else if (target.dataset.session) {
    state.draft.session_inputs[target.dataset.session] = value;
    state.draftDirty = true;
  } else if (target.dataset.index !== undefined && state.draft?.steps[Number(target.dataset.index)] && target.tagName !== "SELECT") {
    const step = state.draft.steps[Number(target.dataset.index)];
    if (target.dataset.input) step.inputs[target.dataset.input] = value;
    if (target.dataset.step && target.dataset.step !== "screenshot") {
      if (target.dataset.step === "instruction") step.inputs.instruction = value;
      else step[target.dataset.step] = value;
    }
    state.draftDirty = true;
  }
});

// Keyboard accessibility: WAI-ARIA tablist arrow navigation & optional Alt+1..5 shortcuts
document.addEventListener("keydown", (event) => {
  const tab = event.target.closest?.('[role="tab"]');
  if (tab && ["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) {
    const tabs = $$('[role="tab"]', tab.parentElement);
    const idx = tabs.indexOf(tab);
    let next = idx;
    if (event.key === "ArrowRight") next = (idx + 1) % tabs.length;
    else if (event.key === "ArrowLeft") next = (idx - 1 + tabs.length) % tabs.length;
    else if (event.key === "Home") next = 0;
    else if (event.key === "End") next = tabs.length - 1;
    event.preventDefault();
    tabs[next].click();
    return;
  }
  if (!state.shortcutsEnabled) return;
  if (!event.altKey || event.ctrlKey || event.shiftKey || event.metaKey || $("#dialog").open ||
      event.target?.matches?.("input,textarea,select,[contenteditable=true]")) return;
  const idx = /^Digit[1-5]$/.test(event.code) ? Number(event.code.at(-1)) - 1 : -1;
  if (idx >= 0 && ROUTE_LIST[idx]) {
    event.preventDefault();
    location.hash = ROUTE_LIST[idx];
    $("#content").focus({ preventScroll: true });
  }
});

// Drag-and-drop template steps
document.addEventListener("dragstart", (event) => {
  const grip = event.target.closest(".pf-drag-handle");
  const row = grip?.closest("[data-drag-index]");
  if (!row) return;
  dragIndex = Number(row.dataset.dragIndex);
  event.dataTransfer.setData("text/plain", String(dragIndex + 1));
  event.dataTransfer.effectAllowed = "move";
});
document.addEventListener("dragover", (event) => {
  if (dragIndex === null) return;
  const row = event.target.closest("[data-drag-index]");
  if (!row) return;
  event.preventDefault();
  $$(".pf-drag-target").forEach((el) => el.classList.remove("pf-drag-target"));
  row.classList.add("pf-drag-target");
});
document.addEventListener("drop", (event) => {
  const row = event.target.closest("[data-drag-index]");
  if (dragIndex === null || !row) return;
  event.preventDefault();
  const targetIdx = Number(row.dataset.dragIndex);
  const [moved] = state.draft.steps.splice(dragIndex, 1);
  state.draft.steps.splice(targetIdx, 0, moved);
  dragIndex = null;
  state.draftDirty = true;
  render();
});
document.addEventListener("dragend", () => {
  dragIndex = null;
  $$(".pf-drag-target").forEach((el) => el.classList.remove("pf-drag-target"));
});

// Header & Dialog Controls
$("#menu-toggle").addEventListener("click", () => {
  const sb = $("#sidebar");
  const collapsed = sb.classList.toggle("pf-collapsed");
  $("#menu-toggle").setAttribute("aria-expanded", String(!collapsed));
});
$("#import-button").addEventListener("click", showImportModal);
$("#export-button").addEventListener("click", showExportModal);
$("#help-button").addEventListener("click", showSettingsHelpModal);
$("#close-dialog").addEventListener("click", () => $("#dialog").close());
$("#dialog-back").addEventListener("click", popDialog);
$("#dialog").addEventListener("close", () => {
  state.consoleJob = null;
  state.activeRunId = null;
  state.dialogStack = [];
});

async function handleRoute() {
  const raw = location.hash.slice(1).split("/")[0] || "overview";
  const redirects = { assets: "devices", apps: "catalogue", batch: "runs", queue: "runs" };
  if (raw === "guide") {
    state.page = "overview";
    render();
    showSettingsHelpModal();
    return;
  }
  state.page = redirects[raw] || (ROUTE_LIST.includes(raw) ? raw : "overview");
  if (!state.config) return;
  if (state.page === "devices" && !state.deviceId && state.devices.length) {
    await selectDevice(state.devices[0].id);
  } else if (state.page === "overview") {
    await refreshData("overview");
    render();
  } else {
    render();
  }
  if (window.innerWidth <= 900) {
    $("#sidebar").classList.add("pf-collapsed");
    $("#menu-toggle").setAttribute("aria-expanded", "false");
  }
}

window.addEventListener("hashchange", () => void handleRoute());

async function poll() {
  if (timerBusy || !state.config) return;
  timerBusy = true;
  try {
    const changed = await refreshData("jobs", "runs");
    if (changed) {
      renderStatusStrip();
      const activeTag = document.activeElement?.tagName;
      if (!["INPUT", "TEXTAREA", "SELECT"].includes(activeTag) && ["overview", "runs"].includes(state.page)) {
        if (state.page === "overview") await refreshData("overview");
        render();
      }
    }
    if (state.consoleJob && $("#console-text")) {
      const res = await api(`console/${encodeURIComponent(state.consoleJob)}`);
      if ($("#console-text")) $("#console-text").textContent = res.console || "No console output yet.";
    }
  } catch {
    // Keep current UI intact during temporary offline pauses.
  } finally {
    timerBusy = false;
  }
}

async function boot() {
  try {
    state.config = await api("bootstrap");
    document.body.classList.toggle("pf-comfortable", localStorage.getItem("puma-density") === "comfortable");
    state.shortcutsEnabled = localStorage.getItem("puma-shortcuts") !== "0";
    state.draft = blankDraft();
    state.batchIdempotencyKey = newIdempotencyKey();

    // Inject crisp pixel-grid SVG icons into the 5 primary destinations
    $$("#nav a").forEach((link) => {
      const route = link.dataset.route;
      link.innerHTML = `${icon(route)}<span>${esc(PAGE_TITLES[route] || route)}</span>`;
    });

    await refreshData("overview", "devices", "runs", "apps", "catalogue", "templates", "jobs", "fixtures", "reconciliations");
    state.appium = state.overview?.appium || null;
    $("#app-ids").innerHTML = state.catalogue.map((a) =>
      `<option value="${esc(a.package)}">${esc(a.name)}</option>`
    ).join("");
    if (state.devices.length) {
      state.deviceId = state.devices[0].id;
      state.workspace = await api(`devices/${encodeURIComponent(state.deviceId)}`);
      state.historyPage = state.workspace.history;
    }
    await handleRoute();
    setInterval(poll, 3500);
  } catch (err) {
    $("#content").innerHTML = `<div class="pf-error-summary">PUMA Canvas unavailable: ${esc(err.message)}</div>`;
  }
}

void boot();
