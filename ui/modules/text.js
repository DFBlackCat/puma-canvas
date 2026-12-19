export function esc(val) {
  return String(val ?? "").replace(/[&<>"']/g, (ch) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[ch]
  );
}

// A display count of expanded action cards, not run attempts or observed outcomes.
export function blueprintActionCount(bp, requested = bp?.repetitions) {
  const snap = bp?.pinned_snapshot || {};
  const parsed = Math.trunc(Number(requested));
  const repetitions = snap.supports_repetitions === false || !Number.isFinite(parsed)
    ? 1 : Math.max(1, Math.min(50, parsed));
  const actions = (snap.steps || []).filter(step => !step.kind || step.kind === "action").length;
  return { actions: actions * repetitions, repetitions };
}

// Display-only identity. Callers still bind the original phone ID.
function basePhoneLabel(phone) {
  return [phone?.nickname, phone?.alias, phone?.model, phone?.id]
    .map(value => String(value || "").trim()).find(Boolean)?.replace(/ \[SIMULATION\]$/, "") || "Test phone";
}

export function phoneDisplayName(phone, roster = []) {
  const label = basePhoneLabel(phone);
  if (!phone?.id) return label;
  const others = roster.filter(candidate => candidate?.id !== phone.id &&
    basePhoneLabel(candidate).toLocaleLowerCase() === label.toLocaleLowerCase());
  const physical = phone.device_origin === "physical" || (!phone.is_synthetic && ["usb","usb adb","wi-fi","wi fi","wireless adb","adb"].includes(String(phone.transport || "").toLowerCase()));
  if (!others.length && !physical) return label;
  const id = String(phone.id);
  const transport = String(phone.transport || "").trim();
  let suffixSize = Math.min(6, id.length);
  while (suffixSize < id.length && others.some(device =>
      String(device.id || "").slice(-suffixSize) === id.slice(-suffixSize))) suffixSize++;
  const suffix = id.slice(-suffixSize);
  const model = String(phone.model || "").trim();
  return [label === id ? (model || "Test phone") : label, model && model.toLowerCase() !== label.toLowerCase() && label !== id ? model : "", transport || (physical ? "Transport unknown" : ""), `ID ${suffixSize < id.length ? "…" : ""}${suffix}`].filter(Boolean).join(" · ");
}

// Display the saved connection record, not a driver or permission verdict.
export function recordedPhoneStatus(phone) {
  if (!phone) return "Phone not in the register";
  if (phone.is_synthetic || phone.recorded_device_kind === "synthetic" || phone.transport === "Simulated fixture") return "Demo fixture";
  return {
    device: "Connected in the saved record",
    offline: "Offline in the saved record",
    unauthorized: "Waiting for phone approval",
  }[phone.state] || "Connection not established";
}

// A saved comparison says nothing about the phone's current app or permission to run.
export function appVersionFindingHtml(row, { target = "", effect = "" } = {}) {
  if (!row) return "";
  const title = {
    differs_from_pin: "App version differs from pin",
    matches_pin: "App version matches pin",
    not_established: "App version not established",
  }[row.comparison] || "App version not established";
  const recorded = row.recorded_version || "Not recorded";
  const pin = row.pinned_version || "Not recorded";
  const source = row.source === "demo_fixture" ? "Demo fixture" :
    row.source === "stored_phone_inventory" ? "Saved app scan" : "Inventory source not established";
  const time = row.recorded_version
    ? (row.observed_at ? `${source} · ${row.observed_at}` : `${source} · Time not recorded`)
    : (row.source === "demo_fixture" ? "No app version in the demo fixture" :
      row.observed_at ? `No app version in the saved scan · ${row.observed_at}` : "No saved app version");
  const freshness = row.latest_scan_failed
    ? (row.recorded_version ? `Earlier record retained; latest app scan failed. ${time}` : "Latest app scan failed; no saved app version.")
    : time;
  return `<span class="ic-version-finding">
    ${target ? `<strong>${esc(target)}</strong>` : ""}
    <strong>${esc(title)}</strong>
    <small>Recorded version: ${esc(recorded)} · PUMA pin: ${esc(pin)}</small>
    <small>${esc(freshness)}</small>
    ${effect ? `<small>${esc(effect)}</small>` : ""}
  </span>`;
}

export function renderAppVersionSection(val, phoneLabel, {liveCheck = false, fullPlan = false} = {}) {
  const op = val.layers?.operational || {};
  const rows = op.saved_app_versions || [];
  if (!rows.length) return "";
  const matches = (issue, row) => issue.device_id === row.device_id && issue.app_id === row.app_id;
  const effect = row => {
    const errors = (op.errors || []).filter(issue => matches(issue, row));
    if (errors.some(issue => issue.code === "version_drift")) return "Blocks a standard run in this check.";
    if (errors.some(issue => issue.fix?.kind === "manage_apps")) return "App not found in the saved inventory. Blocks a standard run in this check.";
    if ((op.warnings || []).some(issue => matches(issue, row) && issue.code === "version_drift")) return "Version warning in this check.";
    return liveCheck ? "No version error reported for this target in this check." : "";
  };
  return `<section class="ic-check-section" aria-label="App versions on file"><h3>App versions on file</h3>
    <p class="ic-muted">${fullPlan ? "Whole-plan records. " : ""}Canvas did not recheck app versions on the phone. A match is not compatibility or permission to run.</p>
    <ul class="ic-driver-checks">${rows.slice(0, 32).map(row => `<li>${appVersionFindingHtml(row, {
      target: row.app + " · " + phoneLabel(row), effect: effect(row),
    })}${row.provider_scope ? `<span>${row.outside_provider_scope ? "Provider scope differs. " : ""}${esc(row.provider_scope)}</span>` : ""}</li>`).join("")}</ul>
    ${rows.length > 32 ? "<p>Only the first 32 app and phone pairs are shown.</p>" : ""}
  </section>`;
}

export function actionSequenceLabel(status) {
  return {compatible: "Can follow this step", prerequisite: "Needs context",
    unknown: "Sequence not established", incompatible: "Cannot follow this step"}[status] || "";
}

export function formatExecDuration(ms) {
  if (ms === null || ms === undefined || ms === "") return "";
  const num = Number(ms);
  if (!Number.isFinite(num) || num < 0) return "";
  if (num < 1000) return Math.round(num) + " ms";
  const totalSec = Math.round(num / 1000);
  if (totalSec < 60) return `${totalSec}s`;
  const m = Math.floor(totalSec / 60);
  const s = totalSec % 60;
  return `${m}m ${String(s).padStart(2, "0")}s`;
}

export function formatTimingOrNotRecorded(ms) {
  if (ms === null || ms === undefined || ms === "") return "Not recorded";
  const num = Number(ms);
  if (!Number.isFinite(num) || num < 0) return "Not recorded";
  if (num < 1000) return `${Math.round(num)}ms`;
  return `${(num / 1000).toFixed(2)}s (${Math.round(num)}ms)`;
}

export function safeCaptureUrl(url) {
  const s = String(url || "").trim();
  return /^\/api\/capture\/[\w-]+\/\d+(?:\?download=1)?$/.test(s) ? s : "";
}

export function captureDownloadUrl(url, explicitDl = "") {
  const dl = safeCaptureUrl(explicitDl);
  if (dl) return dl;
  const base = safeCaptureUrl(url);
  if (!base) return "";
  return base.includes("?download=1") ? base : `${base}?download=1`;
}

export function formatShortTimestamp(iso) {
  if (!iso) return "";
  const ms = Date.parse(iso);
  if (!Number.isFinite(ms)) return String(iso);
  const diffMin = Math.round((Date.now() - ms) / 60000);
  if (diffMin >= 0 && diffMin < 1) return "just now";
  if (diffMin > 0 && diffMin < 60) return `${diffMin}m ago`;
  const diffHr = Math.round(diffMin / 60);
  if (diffHr > 0 && diffHr < 24) return `${diffHr}h ago`;
  return new Date(ms).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
}

export function safeArtifactDownloadUrl(url) {
  return typeof url === "string" && /^\/api\/runs\/[A-Za-z0-9_-]+\/artifacts\/\d+\/download$/.test(url) ? url : "";
}
