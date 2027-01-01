/**
 * PUMA Canvas — Operation OBSERVER UI Panel & Modals
 * Wada No. 179 calm editorial styling with progressive disclosure (light & dark theme safe).
 * All dynamic text is strictly escaped via local esc().
 */

const OBS_CATEGORIES = [
  { id: "incoming_sms", label: "Incoming SMS" },
  { id: "notification", label: "Notification" },
  { id: "os_dialog", label: "OS dialog" },
  { id: "incoming_call", label: "Incoming call" },
  { id: "app_update_notice", label: "App update notice" },
  { id: "network_change", label: "Network change" },
  { id: "clock_shift", label: "Clock shift" },
  { id: "battery_thermal", label: "Battery / thermal" },
  { id: "lock_state", label: "Lock state" },
  { id: "forensic_unmatched_item", label: "Forensic unmatched item" },
  { id: "other", label: "Other" },
];

const OBS_EVENT_SOURCES = [
  { id: "carrier_sms_banner", label: "Carrier SMS banner" },
  { id: "carrier_sms_opened", label: "Carrier SMS opened" },
  { id: "device_screen", label: "Device screen" },
  { id: "forensic_tool_output", label: "Forensic tool output" },
  { id: "system_prompt", label: "System prompt" },
  { id: "external_network", label: "External network" },
  { id: "unknown", label: "Unknown" },
];

const OBS_REVIEW_STATES = [
  { id: "unreviewed", label: "Unreviewed" },
  { id: "acknowledged", label: "Acknowledged" },
  { id: "confirmed_relevant", label: "Confirmed relevant" },
  { id: "benign_noise", label: "Benign noise" },
  { id: "inconclusive", label: "Inconclusive" },
  { id: "unresolved_pending_evidence", label: "Unresolved (pending evidence)" },
];

const OBS_REVIEW_DISPOSITIONS = [
  { id: "retain_test", label: "Retain test" },
  { id: "repeat_test", label: "Repeat test" },
  { id: "exclude_test", label: "Exclude test" },
  { id: "unresolved_pending_evidence", label: "Unresolved (pending evidence)" },
  { id: "benign_noise", label: "Benign noise" },
  { id: "acknowledged", label: "Acknowledged" },
];

const OBS_TIME_BASES = [
  { id: "exact_device_clock", label: "Exact device clock" },
  { id: "exact_host_clock", label: "Exact host clock" },
  { id: "estimated_interval", label: "Estimated interval" },
  { id: "reported_local", label: "Reported local time" },
  { id: "unknown", label: "Unknown" },
];

const MAX_ATTACHMENT_BYTES = 15 * 1024 * 1024;
const ALLOWED_ATTACHMENT_ACCEPT = ".png,.jpg,.jpeg,.webp,.gif,.log,.txt,.xml,.json,.jsonl,.csv,.pdf,.gtl,.eml,.vcf,.html";

const CATEGORY_LABEL = Object.fromEntries(OBS_CATEGORIES.map((c) => [c.id, c.label]));
const SOURCE_LABEL = Object.fromEntries(OBS_EVENT_SOURCES.map((s) => [s.id, s.label]));
const REVIEW_STATE_LABEL = Object.fromEntries(OBS_REVIEW_STATES.map((s) => [s.id, s.label]));
const DISPOSITION_LABEL = Object.fromEntries(OBS_REVIEW_DISPOSITIONS.map((d) => [d.id, d.label]));

let _cachedToken = "";

function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (ch) => (
    { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch]
  ));
}

export function setObserverToken(token) {
  if (token) _cachedToken = String(token);
}

function getToken(explicitToken) {
  if (explicitToken) {
    _cachedToken = String(explicitToken);
    return _cachedToken;
  }
  return _cachedToken;
}

function makeClientEventId() {
  try {
    if (globalThis.crypto && typeof globalThis.crypto.randomUUID === "function") {
      return `obs-ui-${globalThis.crypto.randomUUID()}`;
    }
  } catch { /* fallback below */ }
  return `obs-ui-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
}

/**
 * Format local wall-clock time as ISO-8601 keeping explicit timezone offset (+HH:MM / -HH:MM).
 * Never strips timezone offset to a naive timestamp.
 */
export function localIsoWithOffset(date = new Date()) {
  const pad = (n, len = 2) => String(n).padStart(len, "0");
  const y = date.getFullYear();
  const m = pad(date.getMonth() + 1);
  const d = pad(date.getDate());
  const hh = pad(date.getHours());
  const mm = pad(date.getMinutes());
  const ss = pad(date.getSeconds());
  const offMin = -date.getTimezoneOffset();
  const sign = offMin >= 0 ? "+" : "-";
  const abs = Math.abs(offMin);
  return `${y}-${m}-${d}T${hh}:${mm}:${ss}${sign}${pad(Math.floor(abs / 60))}:${pad(abs % 60)}`;
}

function formatObservedWithOffset(iso, tzOffset) {
  const cleanIso = String(iso || "").trim();
  const cleanOff = String(tzOffset || "").trim();
  if (!cleanIso) return "Time not recorded";
  if (cleanOff) return `${cleanIso} (offset ${cleanOff})`;
  return `${cleanIso} (naive / no offset)`;
}

function ensureObserverStyles() {
  if (typeof document === "undefined") return;
  if (document.getElementById("puma-observer-styles")) return;
  const style = document.createElement("style");
  style.id = "puma-observer-styles";
  style.textContent = `
    .obs-btn-outline {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      padding: 6px 12px;
      border-radius: 6px;
      border: 1px solid var(--puma-warn-border, #DF9A4E);
      background: var(--puma-warn-soft, #FEF4E2);
      color: var(--puma-warn, #8A4F08);
      font: 600 12px/1.2 var(--puma-font-sans, system-ui, sans-serif);
      cursor: pointer;
      white-space: nowrap;
    }
    .obs-btn-outline:hover:not(:disabled) {
      filter: brightness(0.97);
    }
    .obs-btn-outline:focus-visible {
      outline: 2px solid var(--puma-focus-ring, #1C4286);
      outline-offset: 2px;
    }
    .obs-btn-outline:disabled {
      opacity: 0.55;
      cursor: not-allowed;
    }
    .obs-btn-sm {
      padding: 4px 9px;
      font-size: 11.5px;
    }
    .obs-btn-neutral {
      display: inline-flex;
      align-items: center;
      gap: 5px;
      padding: 5px 10px;
      border-radius: 6px;
      border: 1px solid var(--puma-border-strong, #B8C7DC);
      background: var(--puma-bg-surface, #FFFFFF);
      color: var(--puma-text-primary, #14243B);
      font: 500 12px/1.2 var(--puma-font-sans, system-ui, sans-serif);
      cursor: pointer;
      white-space: nowrap;
    }
    .obs-btn-neutral:hover:not(:disabled) {
      background: var(--puma-bg-hover, #E4EDF7);
    }
    .obs-btn-neutral:disabled {
      opacity: 0.55;
      cursor: not-allowed;
    }
    .obs-btn-primary {
      border-color: var(--puma-accent, #1C4286);
      background: var(--puma-accent, #1C4286);
      color: var(--puma-accent-ink, #FFFFFF);
    }
    .obs-btn-primary:hover:not(:disabled) {
      background: var(--puma-accent-hover, #153369);
    }
    dialog.obs-dialog {
      width: min(640px, calc(100vw - 24px));
      max-height: calc(100vh - 32px);
      padding: 0;
      border: 1px solid var(--puma-border-strong, #B8C7DC);
      border-top: 3px solid var(--puma-warn-graphic, #F3A257);
      border-radius: 10px;
      background: var(--puma-bg-surface, #FFFFFF);
      color: var(--puma-text-primary, #14243B);
      box-shadow: var(--puma-shadow-lg, 0 14px 36px rgba(20, 36, 59, 0.18));
      overflow: hidden;
      font-family: var(--puma-font-sans, system-ui, sans-serif);
    }
    dialog.obs-dialog.is-review {
      border-top-color: var(--puma-accent, #1C4286);
    }
    dialog.obs-dialog::backdrop {
      background: var(--puma-bg-scrim, rgba(20, 36, 59, 0.48));
    }
    .obs-dlg-form {
      display: flex;
      flex-direction: column;
      max-height: calc(100vh - 36px);
    }
    .obs-dlg-head {
      display: flex;
      justify-content: space-between;
      align-items: flex-start;
      gap: 12px;
      padding: 14px 16px 12px;
      border-bottom: 1px solid var(--puma-border, #D4DFEE);
      background: var(--puma-bg-elevated, #F9FBFD);
    }
    .obs-dlg-title-wrap {
      display: flex;
      flex-direction: column;
      gap: 5px;
      min-width: 0;
    }
    .obs-dlg-title-wrap h2 {
      margin: 0;
      font-size: 16px;
      font-weight: 650;
      color: var(--puma-text-primary, #14243B);
    }
    .obs-badge {
      display: inline-flex;
      align-items: center;
      gap: 4px;
      width: fit-content;
      padding: 2px 8px;
      border-radius: var(--puma-radius-badge, 4px);
      font-size: 11px;
      font-weight: 600;
      line-height: 1.4;
      border: 1px solid var(--puma-slate-border, #B8C7DC);
      background: var(--puma-slate-pill-bg, #ECF2F9);
      color: var(--puma-slate, #42546D);
    }
    .obs-badge.is-amber {
      border-color: var(--puma-warn-border, #DF9A4E);
      background: var(--puma-warn-soft, #FEF4E2);
      color: var(--puma-warn, #8A4F08);
    }
    .obs-badge.is-accent {
      border-color: var(--puma-accent-border, #8AA9D6);
      background: var(--puma-accent-pill-bg, #E9F0FA);
      color: var(--puma-accent, #1C4286);
    }
    .obs-badge.is-bad {
      border-color: var(--puma-bad-border, #E8998B);
      background: var(--puma-bad-pill-bg, #FDECE9);
      color: var(--puma-bad, #B32B16);
    }
    .obs-badge.is-good {
      border-color: var(--puma-good-border, #9AD1B3);
      background: var(--puma-good-pill-bg, #E6F4EC);
      color: var(--puma-good, #1F7A4C);
    }
    .obs-badge.is-slate {
      border-color: var(--puma-slate-border, #B8C7DC);
      background: var(--puma-slate-pill-bg, #ECF2F9);
      color: var(--puma-slate, #42546D);
    }
    .obs-dlg-x {
      border: 1px solid transparent;
      background: transparent;
      color: var(--puma-text-secondary, #42546D);
      font-size: 20px;
      line-height: 1;
      padding: 2px 7px;
      border-radius: 6px;
      cursor: pointer;
    }
    .obs-dlg-x:hover {
      background: var(--puma-bg-hover, #E4EDF7);
    }
    .obs-dlg-body {
      padding: 14px 16px;
      overflow-y: auto;
      display: flex;
      flex-direction: column;
      gap: 11px;
    }
    .obs-callout {
      padding: 9px 11px;
      border-radius: 7px;
      font-size: 12px;
      line-height: 1.45;
      border: 1px solid var(--puma-warn-border, #DF9A4E);
      background: var(--puma-warn-soft, #FEF4E2);
      color: var(--puma-warn, #8A4F08);
    }
    .obs-callout.is-slate {
      border-color: var(--puma-slate-border, #B8C7DC);
      background: var(--puma-bg-elevated, #F9FBFD);
      color: var(--puma-text-secondary, #42546D);
    }
    .obs-callout.is-err {
      border-color: var(--puma-bad-border, #E8998B);
      background: var(--puma-bad-pill-bg, #FDECE9);
      color: var(--puma-bad, #B32B16);
    }
    .obs-grid-2 {
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 10px;
    }
    @media (max-width: 560px) {
      .obs-grid-2 { grid-template-columns: 1fr; }
    }
    .obs-field {
      display: flex;
      flex-direction: column;
      gap: 4px;
    }
    .obs-field label {
      font-size: 12px;
      font-weight: 600;
      color: var(--puma-text-secondary, #42546D);
    }
    .obs-field input[type="text"],
    .obs-field input[type="file"],
    .obs-field select,
    .obs-field textarea {
      width: 100%;
      box-sizing: border-box;
      padding: 6px 9px;
      border-radius: 6px;
      border: 1px solid var(--puma-border-control, #7389A8);
      background: var(--puma-bg-input, #FFFFFF);
      color: var(--puma-text-primary, #14243B);
      font: 400 12.5px/1.35 var(--puma-font-sans, system-ui, sans-serif);
    }
    .obs-field input.obs-mono,
    .obs-mono {
      font-family: var(--puma-font-mono, ui-monospace, Menlo, Consolas, monospace);
      font-size: 11.5px;
    }
    .obs-hint {
      font-size: 11px;
      color: var(--puma-text-muted, #5E6F87);
      line-height: 1.35;
    }
    .obs-dlg-foot {
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 8px;
      padding: 11px 16px;
      border-top: 1px solid var(--puma-border, #D4DFEE);
      background: var(--puma-bg-elevated, #F9FBFD);
    }
    .obs-dlg-foot-actions {
      display: flex;
      gap: 8px;
      align-items: center;
    }
    .obs-orig-box {
      padding: 9px 11px;
      border-radius: 6px;
      border: 1px solid var(--puma-border, #D4DFEE);
      background: var(--puma-bg-subtle, #ECF2F9);
      font-size: 12px;
      line-height: 1.45;
    }
    .obs-orig-box strong {
      color: var(--puma-text-primary, #14243B);
    }
    .obs-check-inline {
      display: inline-flex;
      align-items: center;
      gap: 7px;
      font-size: 12.5px;
      font-weight: 500;
      color: var(--puma-text-primary, #14243B);
      cursor: pointer;
    }

    /* Environment tab in Journal */
    .obs-env-root {
      padding: 14px 16px 28px;
      overflow-y: auto;
      display: flex;
      flex-direction: column;
      gap: 14px;
      background: var(--puma-bg-base, #F5F8FC);
      color: var(--puma-text-primary, #14243B);
      flex: 1 1 auto;
      min-height: 0;
    }
    .obs-env-toolbar {
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      align-items: center;
      gap: 10px;
      padding: 10px 12px;
      border: 1px solid var(--puma-border, #D4DFEE);
      border-radius: 8px;
      background: var(--puma-bg-surface, #FFFFFF);
    }
    .obs-env-toolbar-left,
    .obs-env-toolbar-right {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 8px;
    }
    .obs-env-select {
      padding: 4px 8px;
      border-radius: 6px;
      border: 1px solid var(--puma-border-control, #7389A8);
      background: var(--puma-bg-input, #FFFFFF);
      color: var(--puma-text-primary, #14243B);
      font-size: 12px;
    }
    .obs-summary-strip {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(195px, 1fr));
      gap: 10px;
    }
    .obs-summary-card {
      padding: 10px 12px;
      border-radius: 8px;
      border: 1px solid var(--puma-border, #D4DFEE);
      background: var(--puma-bg-surface, #FFFFFF);
      display: flex;
      flex-direction: column;
      gap: 6px;
    }
    .obs-summary-card-head {
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 6px;
      font-weight: 600;
      font-size: 13px;
    }
    .obs-summary-metrics {
      display: flex;
      flex-wrap: wrap;
      gap: 6px 12px;
      font-size: 11.5px;
      color: var(--puma-text-secondary, #42546D);
    }
    .obs-dev-card {
      border: 1px solid var(--puma-border, #D4DFEE);
      border-radius: 9px;
      background: var(--puma-bg-surface, #FFFFFF);
      overflow: hidden;
    }
    .obs-dev-card > summary {
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      align-items: center;
      gap: 8px;
      padding: 10px 14px;
      cursor: pointer;
      list-style: none;
      font-weight: 600;
      font-size: 13.5px;
      background: var(--puma-bg-elevated, #F9FBFD);
      border-bottom: 1px solid transparent;
    }
    .obs-dev-card[open] > summary {
      border-bottom-color: var(--puma-border, #D4DFEE);
    }
    .obs-dev-card > summary::-webkit-details-marker { display: none; }
    .obs-dev-body {
      padding: 12px 14px 14px;
      display: flex;
      flex-direction: column;
      gap: 14px;
    }
    .obs-sec {
      display: flex;
      flex-direction: column;
      gap: 8px;
    }
    .obs-sec-head {
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      align-items: center;
      gap: 8px;
    }
    .obs-sec-head h4 {
      margin: 0;
      font-size: 12.5px;
      font-weight: 650;
      color: var(--puma-text-primary, #14243B);
    }
    .obs-item {
      border: 1px solid var(--puma-border, #D4DFEE);
      border-radius: 7px;
      padding: 9px 11px;
      background: var(--puma-bg-surface, #FFFFFF);
      display: flex;
      flex-direction: column;
      gap: 6px;
    }
    .obs-item.is-amber {
      border-left: 3px solid var(--puma-warn-graphic, #F3A257);
    }
    .obs-item.is-diff {
      border-left: 3px solid var(--puma-bad-graphic, #DD4027);
    }
    .obs-item.is-retracted {
      opacity: 0.72;
    }
    .obs-item-top {
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      align-items: flex-start;
      gap: 8px;
    }
    .obs-item-badges {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 5px;
    }
    .obs-item-meta {
      font-size: 11.5px;
      color: var(--puma-text-muted, #5E6F87);
      display: flex;
      flex-wrap: wrap;
      gap: 4px 12px;
    }
    .obs-compare-grid {
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 8px;
      margin-top: 4px;
    }
    @media (max-width: 640px) {
      .obs-compare-grid { grid-template-columns: 1fr; }
    }
    .obs-compare-col {
      padding: 7px 9px;
      border-radius: 6px;
      border: 1px solid var(--puma-border, #D4DFEE);
      background: var(--puma-bg-subtle, #ECF2F9);
      font-size: 11.5px;
      line-height: 1.4;
      overflow-wrap: anywhere;
    }
    .obs-empty {
      padding: 18px 16px;
      border: 1px dashed var(--puma-border-strong, #B8C7DC);
      border-radius: 8px;
      background: var(--puma-bg-surface, #FFFFFF);
      color: var(--puma-text-secondary, #42546D);
      font-size: 12.5px;
      line-height: 1.5;
    }
    .obs-rev-details summary {
      cursor: pointer;
      font-size: 11.5px;
      color: var(--puma-accent, #1C4286);
      font-weight: 500;
    }
    .obs-action-link {
      border: 1px solid var(--puma-accent-border, #8AA9D6);
      background: var(--puma-accent-pill-bg, #E9F0FA);
      color: var(--puma-accent, #1C4286);
      border-radius: 5px;
      padding: 2px 7px;
      font-size: 11px;
      font-weight: 600;
      cursor: pointer;
    }
    .obs-action-link:hover {
      filter: brightness(0.96);
    }
  `;
  document.head.appendChild(style);
}

async function observerFetchJson(path, { method = "GET", body = undefined, token = "" } = {}) {
  const tok = getToken(token);
  const headers = { ...(tok ? { "X-PUMA-Token": tok } : {}) };
  if (body !== undefined) {
    headers["Content-Type"] = "application/json";
  }
  const resp = await fetch(path, {
    method,
    headers,
    ...(body !== undefined ? { body: JSON.stringify(body) } : {}),
  });
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    const err = new Error(data.error || `Request failed (${resp.status})`);
    err.status = resp.status;
    err.current = data.current || null;
    throw err;
  }
  return data;
}

async function fileToBase64(file) {
  const buf = await file.arrayBuffer();
  const bytes = new Uint8Array(buf);
  let binary = "";
  const chunkSize = 0x8000;
  for (let i = 0; i < bytes.length; i += chunkSize) {
    binary += String.fromCharCode(...bytes.subarray(i, i + chunkSize));
  }
  return btoa(binary);
}

function parseFilenameFromDisposition(header, fallback) {
  const raw = String(header || "");
  const m = raw.match(/filename="([^"]+)"/i) || raw.match(/filename=([^;\s]+)/i);
  const name = m ? m[1].trim() : fallback;
  return name.replace(/[\x00-\x1f\x7f"\\/;]+/g, "_").trim() || fallback;
}

async function downloadObserverExport({ deviceId = "", scenarioRunId = "", epochId = "", token = "" } = {}) {
  const tok = getToken(token);
  const resp = await fetch("/api/observer/export", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      ...(tok ? { "X-PUMA-Token": tok } : {}),
    },
    body: JSON.stringify({
      device_id: deviceId || "",
      scenario_run_id: scenarioRunId || "",
      epoch_id: epochId || "",
      stem: deviceId ? `observer-${deviceId.slice(0, 12)}` : "observer",
    }),
  });
  if (!resp.ok) {
    const data = await resp.json().catch(() => ({}));
    throw new Error(data.error || `Export failed (${resp.status})`);
  }
  const blob = await resp.blob();
  const fname = parseFilenameFromDisposition(
    resp.headers.get("Content-Disposition"),
    "observer-environment-observations.zip",
  );
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = fname;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 30_000);
  return fname;
}

function deviceLabel(dev) {
  if (!dev) return "Device";
  return String(dev.alias || dev.friendly_name || dev.display_label || dev.model || dev.id || "Device").trim();
}

function buildDeviceOptions(devices, selectedId, fallbackAlias = "") {
  const list = Array.isArray(devices) ? devices : [];
  const seen = new Set();
  const opts = [];
  for (const d of list) {
    if (!d?.id || seen.has(d.id)) continue;
    seen.add(d.id);
    opts.push(`<option value="${esc(d.id)}"${d.id === selectedId ? " selected" : ""}>${esc(deviceLabel(d))}</option>`);
  }
  if (selectedId && !seen.has(selectedId)) {
    opts.unshift(`<option value="${esc(selectedId)}" selected>${esc(fallbackAlias || selectedId)}</option>`);
  }
  if (!opts.length) {
    return `<option value="">No registered devices</option>`;
  }
  return opts.join("");
}

function createDialog(cls = "") {
  ensureObserverStyles();
  const dlg = document.createElement("dialog");
  dlg.className = `obs-dialog${cls ? ` ${cls}` : ""}`;
  document.body.appendChild(dlg);
  dlg.addEventListener("close", () => {
    dlg.remove();
  }, { once: true });
  return dlg;
}

function snapshotSummaryText(snap) {
  if (!snap || typeof snap !== "object") return "No snapshot recorded.";
  const parts = [];
  if (snap.category) parts.push(`Category: ${CATEGORY_LABEL[snap.category] || snap.category}`);
  if (snap.event_source) parts.push(`Source: ${SOURCE_LABEL[snap.event_source] || snap.event_source}`);
  if (snap.target_identifier) parts.push(`Target: ${snap.target_identifier}`);
  if (snap.field) parts.push(`Field: ${snap.field}`);
  if (snap.before_value !== undefined || snap.after_value !== undefined) {
    parts.push(`${snap.before_value || "(empty)"} → ${snap.after_value || "(empty)"}`);
  }
  if (snap.description) parts.push(`Description: ${snap.description}`);
  if (snap.observed_at_utc) parts.push(`Observed: ${formatObservedWithOffset(snap.observed_at_utc, snap.observed_tz_offset)}`);
  if (snap.retracted) parts.push(`Retracted: ${snap.retraction_reason || "yes"}`);
  return parts.length ? parts.join(" · ") : JSON.stringify(snap);
}

export function openRecordObservationModal({
  deviceId = "",
  deviceAlias = "",
  scenarioRunId = "",
  runId = "",
  stepId = "",
  stepLabel = "",
  devices = null,
  token = "",
  onSaved = null,
} = {}) {
  if (typeof document === "undefined") return null;
  if (token) setObserverToken(token);
  const clientEventId = makeClientEventId();
  const cleanSrun = String(scenarioRunId || "").trim();
  const cleanRun = String(runId || "").trim();
  const cleanStep = String(stepId || "").trim();
  const cleanStepLabel = String(stepLabel || cleanStep || "").trim();
  const defaultObserved = localIsoWithOffset(new Date());
  const deviceList = Array.isArray(devices) ? devices : [];
  const initialDeviceId = String(deviceId || deviceList[0]?.id || "").trim();

  const dlg = createDialog();
  const contextBadge = cleanSrun
    ? `<span class="obs-badge is-slate">Temporal context only · does not assert causal link to this step</span>`
    : `<span class="obs-badge is-slate">Between runs · linked to device only</span>`;
  const stepContextHtml = (cleanSrun || cleanStep)
    ? `<div class="obs-callout is-slate">
        <strong>Run context (read-only):</strong>
        ${cleanSrun ? `Scenario run <span class="obs-mono">${esc(cleanSrun)}</span>` : ""}
        ${cleanStepLabel ? ` · Step: ${esc(cleanStepLabel)}` : ""}
        — stored as temporal context only; does not assert that this event caused or followed the step.
      </div>`
    : "";

  dlg.innerHTML = `
    <form class="obs-dlg-form" method="dialog" novalidate>
      <div class="obs-dlg-head">
        <div class="obs-dlg-title-wrap">
          <div class="obs-item-badges">
            <span class="obs-badge is-amber">External observation · Out of scenario</span>
            ${contextBadge}
          </div>
          <h2>Record external observation</h2>
        </div>
        <button type="button" class="obs-dlg-x" data-obs-cancel aria-label="Cancel and close">×</button>
      </div>
      <div class="obs-dlg-body">
        <div class="obs-callout">
          Canvas did not perform this action. Scenario and manual-action counts do not change.
        </div>
        ${stepContextHtml}
        <div class="obs-grid-2">
          <div class="obs-field">
            <label for="obs-rec-device">Device *</label>
            <select id="obs-rec-device" name="device_id" required>
              ${buildDeviceOptions(deviceList, initialDeviceId, deviceAlias)}
            </select>
          </div>
          <div class="obs-field">
            <label for="obs-rec-category">Category *</label>
            <select id="obs-rec-category" name="category">
              ${OBS_CATEGORIES.map((c) => `<option value="${esc(c.id)}">${esc(c.label)}</option>`).join("")}
            </select>
          </div>
        </div>
        <div class="obs-grid-2">
          <div class="obs-field">
            <label for="obs-rec-source">Event source *</label>
            <select id="obs-rec-source" name="event_source">
              ${OBS_EVENT_SOURCES.map((s) => `<option value="${esc(s.id)}">${esc(s.label)}</option>`).join("")}
            </select>
            <span class="obs-hint">Where the event appeared — distinct from who recorded it.</span>
          </div>
          <div class="obs-field">
            <label for="obs-rec-recorder">Recorder name</label>
            <input id="obs-rec-recorder" name="recorder_name" type="text" maxlength="200" value="practitioner" placeholder="e.g. practitioner initials or analyst">
          </div>
        </div>
        <div class="obs-grid-2">
          <div class="obs-field">
            <label for="obs-rec-observed">Observed time (ISO-8601 with offset)</label>
            <input id="obs-rec-observed" class="obs-mono" name="observed_at_utc" type="text" value="${esc(defaultObserved)}" placeholder="YYYY-MM-DDTHH:MM:SS+00:00">
            <span class="obs-hint">Timezone offset is preserved verbatim (e.g. +00:00 or +01:00).</span>
          </div>
          <div class="obs-field">
            <label for="obs-rec-time-basis">Time basis</label>
            <select id="obs-rec-time-basis" name="time_basis">
              ${OBS_TIME_BASES.map((t) => `<option value="${esc(t.id)}"${t.id === "reported_local" ? " selected" : ""}>${esc(t.label)}</option>`).join("")}
            </select>
          </div>
        </div>
        <details class="obs-rev-details">
          <summary>Optional occurrence interval bounds</summary>
          <div class="obs-grid-2" style="margin-top:8px;">
            <div class="obs-field">
              <label for="obs-rec-start">Occurred start (ISO-8601)</label>
              <input id="obs-rec-start" class="obs-mono" name="occurred_start_utc" type="text" placeholder="YYYY-MM-DDTHH:MM:SS+00:00">
            </div>
            <div class="obs-field">
              <label for="obs-rec-end">Occurred end (ISO-8601)</label>
              <input id="obs-rec-end" class="obs-mono" name="occurred_end_utc" type="text" placeholder="YYYY-MM-DDTHH:MM:SS+00:00">
            </div>
          </div>
        </details>
        <div class="obs-field">
          <label for="obs-rec-desc">Brief description *</label>
          <textarea id="obs-rec-desc" name="description" rows="3" maxlength="2000" required placeholder="Describe what appeared on the device or in forensic output. Do not enter passwords, serials, or UDIDs."></textarea>
        </div>
        <div class="obs-field">
          <label for="obs-rec-file">Optional evidence attachment</label>
          <input id="obs-rec-file" type="file" accept="${esc(ALLOWED_ATTACHMENT_ACCEPT)}">
          <span class="obs-hint">Max 15 MB. Screenshot, log, XML, JSON, CSV, or PDF. Stored under DATA/observer_attachments with SHA-256 verification.</span>
        </div>
        <div id="obs-rec-error" class="obs-callout is-err" role="alert" hidden></div>
      </div>
      <div class="obs-dlg-foot">
        <span class="obs-hint obs-mono" title="Stable idempotency key for this modal session">Key: ${esc(clientEventId.slice(0, 18))}…</span>
        <div class="obs-dlg-foot-actions">
          <button type="button" class="obs-btn-neutral" data-obs-cancel>Cancel</button>
          <button type="submit" class="obs-btn-outline" id="obs-rec-submit">Save external observation</button>
        </div>
      </div>
    </form>
  `;

  const form = dlg.querySelector("form");
  const errBox = dlg.querySelector("#obs-rec-error");
  const submitBtn = dlg.querySelector("#obs-rec-submit");
  const cancelBtns = dlg.querySelectorAll("[data-obs-cancel]");
  const showErr = (msg) => {
    errBox.textContent = String(msg || "Could not save observation.");
    errBox.hidden = false;
  };
  cancelBtns.forEach((btn) => btn.addEventListener("click", () => dlg.close("cancel")));

  form.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    errBox.hidden = true;
    const devVal = String(dlg.querySelector("#obs-rec-device").value || "").trim();
    const descVal = String(dlg.querySelector("#obs-rec-desc").value || "").trim();
    const obsTimeVal = String(dlg.querySelector("#obs-rec-observed").value || "").trim();
    const startVal = String(dlg.querySelector("#obs-rec-start").value || "").trim();
    const endVal = String(dlg.querySelector("#obs-rec-end").value || "").trim();
    if (!devVal) return showErr("Select a device before saving.");
    if (!descVal) return showErr("Enter a brief description of the observed event.");

    submitBtn.disabled = true;
    submitBtn.textContent = "Saving…";
    try {
      const payload = {
        client_event_id: clientEventId,
        device_id: devVal,
        category: String(dlg.querySelector("#obs-rec-category").value || "other"),
        event_source: String(dlg.querySelector("#obs-rec-source").value || "unknown"),
        recorder_type: "practitioner",
        recorder_name: String(dlg.querySelector("#obs-rec-recorder").value || "practitioner").trim() || "practitioner",
        time_basis: String(dlg.querySelector("#obs-rec-time-basis").value || "unknown"),
        observed_at_utc: obsTimeVal,
        occurred_start_utc: startVal,
        occurred_end_utc: endVal,
        description: descVal,
        scenario_run_id: cleanSrun,
        run_id: cleanRun,
        node_id: cleanStep,
        details: cleanStepLabel ? { step_label_context: cleanStepLabel } : {},
      };
      const fileInput = dlg.querySelector("#obs-rec-file");
      const file = fileInput?.files?.[0] || null;
      if (file) {
        if (file.size > MAX_ATTACHMENT_BYTES) {
          throw new Error("Attachment exceeds the 15 MB limit.");
        }
        const b64 = await fileToBase64(file);
        payload.attachments = [{ filename: file.name, content_base64: b64 }];
      }
      const res = await observerFetchJson("/api/observer/observations", {
        method: "POST",
        body: payload,
        token,
      });
      dlg.close("saved");
      if (typeof onSaved === "function") await onSaved(res.observation || res);
    } catch (err) {
      showErr(err?.message || "Failed to save external observation.");
      submitBtn.disabled = false;
      submitBtn.textContent = "Save external observation";
    }
  });

  dlg.showModal();
  // Safe Cancel default so stray Enter cannot accidentally submit an empty note.
  const cancelDefault = dlg.querySelector(".obs-dlg-foot [data-obs-cancel]");
  cancelDefault?.focus();
  return dlg;
}

export function openAmendObservationModal(obs, { token = "", onSaved = null } = {}) {
  if (typeof document === "undefined" || !obs) return null;
  if (token) setObserverToken(token);
  const rootId = String(obs.root_observation_id || obs.id || "");
  const clientEventId = makeClientEventId();
  const dlg = createDialog();

  dlg.innerHTML = `
    <form class="obs-dlg-form" method="dialog" novalidate>
      <div class="obs-dlg-head">
        <div class="obs-dlg-title-wrap">
          <div class="obs-item-badges">
            <span class="obs-badge is-amber">Amend observation · Rev ${esc(obs.revision_n || 1)} → ${esc(Number(obs.revision_n || 1) + 1)}</span>
            <span class="obs-badge is-slate">Append-only</span>
          </div>
          <h2>Amend external observation</h2>
        </div>
        <button type="button" class="obs-dlg-x" data-obs-cancel aria-label="Cancel and close">×</button>
      </div>
      <div class="obs-dlg-body">
        <div class="obs-orig-box">
          <strong>Current record (read-only snapshot)</strong><br>
          ${esc(snapshotSummaryText(obs))}
        </div>
        <div class="obs-grid-2">
          <div class="obs-field">
            <label for="obs-am-category">Category</label>
            <select id="obs-am-category">
              ${OBS_CATEGORIES.map((c) => `<option value="${esc(c.id)}"${c.id === obs.category ? " selected" : ""}>${esc(c.label)}</option>`).join("")}
            </select>
          </div>
          <div class="obs-field">
            <label for="obs-am-source">Event source</label>
            <select id="obs-am-source">
              ${OBS_EVENT_SOURCES.map((s) => `<option value="${esc(s.id)}"${s.id === obs.event_source ? " selected" : ""}>${esc(s.label)}</option>`).join("")}
            </select>
          </div>
        </div>
        <div class="obs-grid-2">
          <div class="obs-field">
            <label for="obs-am-review-state">Review state</label>
            <select id="obs-am-review-state">
              ${OBS_REVIEW_STATES.map((s) => `<option value="${esc(s.id)}"${s.id === obs.review_state ? " selected" : ""}>${esc(s.label)}</option>`).join("")}
            </select>
          </div>
          <div class="obs-field" style="justify-content:center;padding-top:16px;">
            <label class="obs-check-inline">
              <input id="obs-am-retracted" type="checkbox"${obs.retracted ? " checked" : ""}>
              <span>Mark as retracted (original remains preserved)</span>
            </label>
          </div>
        </div>
        <div class="obs-field">
          <label for="obs-am-desc">Updated description</label>
          <textarea id="obs-am-desc" rows="3" maxlength="2000">${esc(obs.description || "")}</textarea>
        </div>
        <div class="obs-field">
          <label for="obs-am-reason">Amendment / retraction reason *</label>
          <input id="obs-am-reason" type="text" maxlength="500" required placeholder="Explain why this revision is being appended">
        </div>
        <div id="obs-am-error" class="obs-callout is-err" role="alert" hidden></div>
      </div>
      <div class="obs-dlg-foot">
        <span class="obs-hint obs-mono">expected_revision: ${esc(obs.revision_n || 1)}</span>
        <div class="obs-dlg-foot-actions">
          <button type="button" class="obs-btn-neutral" data-obs-cancel>Cancel</button>
          <button type="submit" class="obs-btn-outline" id="obs-am-submit">Save revision</button>
        </div>
      </div>
    </form>
  `;

  const form = dlg.querySelector("form");
  const errBox = dlg.querySelector("#obs-am-error");
  const submitBtn = dlg.querySelector("#obs-am-submit");
  dlg.querySelectorAll("[data-obs-cancel]").forEach((btn) => btn.addEventListener("click", () => dlg.close("cancel")));

  form.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    errBox.hidden = true;
    const reason = String(dlg.querySelector("#obs-am-reason").value || "").trim();
    if (!reason) {
      errBox.textContent = "Amendment reason is required.";
      errBox.hidden = false;
      return;
    }
    const retracted = Boolean(dlg.querySelector("#obs-am-retracted").checked);
    submitBtn.disabled = true;
    submitBtn.textContent = "Saving…";
    try {
      const res = await observerFetchJson(`/api/observer/observations/${encodeURIComponent(rootId)}/amend`, {
        method: "POST",
        token,
        body: {
          client_event_id: clientEventId,
          expected_revision: Number(obs.revision_n || 1),
          category: String(dlg.querySelector("#obs-am-category").value || obs.category),
          event_source: String(dlg.querySelector("#obs-am-source").value || obs.event_source),
          review_state: String(dlg.querySelector("#obs-am-review-state").value || obs.review_state),
          description: String(dlg.querySelector("#obs-am-desc").value || "").trim(),
          retracted,
          amendment_reason: reason,
          retraction_reason: retracted ? reason : "",
        },
      });
      dlg.close("saved");
      if (typeof onSaved === "function") await onSaved(res.observation || res);
    } catch (err) {
      errBox.textContent = err?.message || "Could not amend observation.";
      errBox.hidden = false;
      submitBtn.disabled = false;
      submitBtn.textContent = "Save revision";
    }
  });

  dlg.showModal();
  dlg.querySelector(".obs-dlg-foot [data-obs-cancel]")?.focus();
  return dlg;
}

export function openRecordReviewModal({
  targetKind = "observation",
  targetId = "",
  targetRevisionId = "",
  deviceId = "",
  deviceEpochId = "",
  scenarioRunId = "",
  originalSnapshot = null,
  affectedActionIds = [],
  token = "",
  onSaved = null,
} = {}) {
  if (typeof document === "undefined") return null;
  if (token) setObserverToken(token);
  const dlg = createDialog("is-review");
  const initialActions = Array.isArray(affectedActionIds) ? affectedActionIds.filter(Boolean).join(", ") : "";

  dlg.innerHTML = `
    <form class="obs-dlg-form" method="dialog" novalidate>
      <div class="obs-dlg-head">
        <div class="obs-dlg-title-wrap">
          <div class="obs-item-badges">
            <span class="obs-badge is-accent">Practitioner review decision</span>
            <span class="obs-badge is-slate">Append-only</span>
          </div>
          <h2>Record review disposition</h2>
        </div>
        <button type="button" class="obs-dlg-x" data-obs-cancel aria-label="Cancel and close">×</button>
      </div>
      <div class="obs-dlg-body">
        <div class="obs-orig-box">
          <strong>Original snapshot (${esc(targetKind)} · <span class="obs-mono">${esc(targetId)}</span>)</strong><br>
          ${esc(snapshotSummaryText(originalSnapshot))}
        </div>
        <div class="obs-grid-2">
          <div class="obs-field">
            <label for="obs-rv-disp">Disposition *</label>
            <select id="obs-rv-disp">
              ${OBS_REVIEW_DISPOSITIONS.map((d) => `<option value="${esc(d.id)}">${esc(d.label)}</option>`).join("")}
            </select>
          </div>
          <div class="obs-field">
            <label for="obs-rv-reviewer">Reviewer</label>
            <input id="obs-rv-reviewer" type="text" maxlength="120" value="practitioner">
          </div>
        </div>
        <div class="obs-field">
          <label for="obs-rv-actions">Affected action IDs (comma-separated, optional)</label>
          <input id="obs-rv-actions" class="obs-mono" type="text" value="${esc(initialActions)}" placeholder="entry-1, entry-2">
        </div>
        <div class="obs-field">
          <label for="obs-rv-rationale">Rationale *</label>
          <textarea id="obs-rv-rationale" rows="3" maxlength="2000" required placeholder="Explain how this event or version difference affects the interpretation of the test."></textarea>
        </div>
        <div id="obs-rv-error" class="obs-callout is-err" role="alert" hidden></div>
      </div>
      <div class="obs-dlg-foot">
        <span class="obs-hint">Reviews never alter historical observations or checkpoints.</span>
        <div class="obs-dlg-foot-actions">
          <button type="button" class="obs-btn-neutral" data-obs-cancel>Cancel</button>
          <button type="submit" class="obs-btn-neutral obs-btn-primary" id="obs-rv-submit">Save review</button>
        </div>
      </div>
    </form>
  `;

  const form = dlg.querySelector("form");
  const errBox = dlg.querySelector("#obs-rv-error");
  const submitBtn = dlg.querySelector("#obs-rv-submit");
  dlg.querySelectorAll("[data-obs-cancel]").forEach((btn) => btn.addEventListener("click", () => dlg.close("cancel")));

  form.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    errBox.hidden = true;
    const rationale = String(dlg.querySelector("#obs-rv-rationale").value || "").trim();
    if (!rationale) {
      errBox.textContent = "Rationale is required.";
      errBox.hidden = false;
      return;
    }
    const actionIds = String(dlg.querySelector("#obs-rv-actions").value || "")
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);
    submitBtn.disabled = true;
    submitBtn.textContent = "Saving…";
    try {
      const res = await observerFetchJson("/api/observer/reviews", {
        method: "POST",
        token,
        body: {
          target_kind: targetKind,
          target_id: targetId,
          target_revision_id: targetRevisionId || "",
          device_id: deviceId || "",
          device_epoch_id: deviceEpochId || "",
          scenario_run_id: scenarioRunId || "",
          reviewer: String(dlg.querySelector("#obs-rv-reviewer").value || "practitioner").trim() || "practitioner",
          disposition: String(dlg.querySelector("#obs-rv-disp").value || "unresolved_pending_evidence"),
          affected_action_ids: actionIds,
          rationale,
          original_snapshot: originalSnapshot && typeof originalSnapshot === "object" ? originalSnapshot : {},
        },
      });
      dlg.close("saved");
      if (typeof onSaved === "function") await onSaved(res.review || res);
    } catch (err) {
      errBox.textContent = err?.message || "Could not record review.";
      errBox.hidden = false;
      submitBtn.disabled = false;
      submitBtn.textContent = "Save review";
    }
  });

  dlg.showModal();
  dlg.querySelector(".obs-dlg-foot [data-obs-cancel]")?.focus();
  return dlg;
}

export async function renderEnvironmentTab(container, {
  deviceFilter = "",
  scenarioRunIdFilter = "",
  devices = [],
  token = "",
  onJumpToEntry = null,
  onOpenSettings = null,
} = {}) {
  if (!container || typeof document === "undefined") return;
  ensureObserverStyles();
  if (token) setObserverToken(token);

  const devFilterClean = String(deviceFilter || "").trim();
  const srunFilterClean = String(scenarioRunIdFilter || "").trim();
  const deviceList = Array.isArray(devices) ? devices : [];
  const devNameById = new Map(deviceList.map((d) => [d.id, deviceLabel(d)]));

  container.innerHTML = `<div class="obs-env-root"><div class="obs-empty">Loading environment observations and checkpoints…</div></div>`;

  let statusData;
  let obsList = [];
  let chkList = [];
  let revList = [];
  const analyses = new Map();
  let loadError = "";

  try {
    const obsQs = new URLSearchParams({ include_history: "1", include_retracted: "1" });
    const chkQs = new URLSearchParams({ limit: "1000" });
    const revQs = new URLSearchParams();
    if (devFilterClean) {
      obsQs.set("device_id", devFilterClean);
      chkQs.set("device_id", devFilterClean);
      revQs.set("device_id", devFilterClean);
    }
    if (srunFilterClean) {
      obsQs.set("scenario_run_id", srunFilterClean);
      chkQs.set("scenario_run_id", srunFilterClean);
      revQs.set("scenario_run_id", srunFilterClean);
    }

    const [stRes, obRes, chRes, rvRes] = await Promise.all([
      observerFetchJson("/api/observer/status", { token }),
      observerFetchJson(`/api/observer/observations?${obsQs.toString()}`, { token }),
      observerFetchJson(`/api/observer/checkpoints?${chkQs.toString()}`, { token }),
      observerFetchJson(`/api/observer/reviews${revQs.toString() ? `?${revQs.toString()}` : ""}`, { token }),
    ]);
    statusData = stRes || {};
    obsList = Array.isArray(obRes?.observations) ? obRes.observations : [];
    chkList = Array.isArray(chRes?.checkpoints) ? chRes.checkpoints : [];
    revList = Array.isArray(rvRes?.reviews) ? rvRes.reviews : [];

    const activeDevIds = new Set();
    if (devFilterClean) activeDevIds.add(devFilterClean);
    for (const o of obsList) if (o.device_id) activeDevIds.add(o.device_id);
    for (const c of chkList) if (c.device_id) activeDevIds.add(c.device_id);
    for (const r of revList) if (r.device_id) activeDevIds.add(r.device_id);

    await Promise.all(Array.from(activeDevIds).map(async (did) => {
      try {
        const anRes = await observerFetchJson(`/api/observer/analysis?device_id=${encodeURIComponent(did)}`, { token });
        if (anRes?.analysis) analyses.set(did, anRes.analysis);
      } catch { /* non-fatal per device */ }
    }));
  } catch (err) {
    loadError = err?.message || "Could not load Observer records.";
    statusData = { checkpoints_enabled: false, live_capture_allowed: false };
  }

  const allDevIds = new Set();
  if (devFilterClean) allDevIds.add(devFilterClean);
  for (const o of obsList) if (o.device_id) allDevIds.add(o.device_id);
  for (const c of chkList) if (c.device_id) allDevIds.add(c.device_id);
  for (const r of revList) if (r.device_id) allDevIds.add(r.device_id);
  const sortedDevIds = Array.from(allDevIds).sort((a, b) => (
    (devNameById.get(a) || a).localeCompare(devNameById.get(b) || b)
  ));

  const obsByDev = new Map();
  const revByDev = new Map();
  const chkByDev = new Map();
  for (const did of sortedDevIds) {
    obsByDev.set(did, []);
    revByDev.set(did, []);
    chkByDev.set(did, []);
  }
  for (const o of obsList) {
    if (!obsByDev.has(o.device_id)) obsByDev.set(o.device_id, []);
    obsByDev.get(o.device_id).push(o);
  }
  for (const r of revList) {
    const key = r.device_id || (sortedDevIds[0] || "__unscoped__");
    if (!revByDev.has(key)) revByDev.set(key, []);
    revByDev.get(key).push(r);
  }
  for (const c of chkList) {
    if (!chkByDev.has(c.device_id)) chkByDev.set(c.device_id, []);
    chkByDev.get(c.device_id).push(c);
  }

  const checkpointsEnabled = Boolean(statusData?.checkpoints_enabled);
  const liveAllowed = Boolean(statusData?.live_capture_allowed);
  const hasAnyRows = obsList.length > 0 || chkList.length > 0 || revList.length > 0;
  const collectDeviceDefault = devFilterClean || deviceList[0]?.id || sortedDevIds[0] || "";

  const summaryCardsHtml = sortedDevIds.map((did) => {
    const dObs = obsByDev.get(did) || [];
    const dRev = revByDev.get(did) || [];
    const dAn = analyses.get(did) || {};
    const diffs = Array.isArray(dAn.differences) ? dAn.differences : [];
    const warns = Array.isArray(dAn.coverage_warnings) ? dAn.coverage_warnings : [];
    const gaps = Array.isArray(dAn.gaps) ? dAn.gaps : [];
    const label = devNameById.get(did) || dObs[0]?.device_label || did;
    return `
      <div class="obs-summary-card">
        <div class="obs-summary-card-head">
          <span>${esc(label)}</span>
          ${diffs.length ? `<span class="obs-badge is-bad">${diffs.length} diff${diffs.length === 1 ? "" : "s"}</span>` : `<span class="obs-badge is-slate">No diffs</span>`}
        </div>
        <div class="obs-summary-metrics">
          <span><strong>${dObs.length}</strong> obs</span>
          <span><strong>${diffs.length}</strong> version diff${diffs.length === 1 ? "" : "s"}</span>
          <span><strong>${warns.length + gaps.length}</strong> gap${warns.length + gaps.length === 1 ? "" : "s"} / unavailable</span>
          <span><strong>${dRev.length}</strong> review${dRev.length === 1 ? "" : "s"}</span>
        </div>
      </div>`;
  }).join("");

  const renderObservationCard = (obs) => {
    const hist = Array.isArray(obs.revisions) && obs.revisions.length ? obs.revisions : [obs];
    const orig = hist[0];
    const contextBadge = obs.scenario_run_id
      ? `<span class="obs-badge is-slate">Temporal context only</span>`
      : `<span class="obs-badge is-slate">Between runs</span>`;
    const histHtml = hist.length > 1
      ? `<details class="obs-rev-details">
          <summary>Revision history (${hist.length} versions)</summary>
          <div class="obs-compare-grid">
            <div class="obs-compare-col">
              <strong>Original (Rev ${esc(orig.revision_n)})</strong><br>
              ${esc(orig.description || "(empty)")}<br>
              <span class="obs-hint">${esc(CATEGORY_LABEL[orig.category] || orig.category)} · ${esc(SOURCE_LABEL[orig.event_source] || orig.event_source)}</span>
            </div>
            <div class="obs-compare-col">
              <strong>Current (Rev ${esc(obs.revision_n)})</strong><br>
              ${esc(obs.description || "(empty)")}<br>
              <span class="obs-hint">Reason: ${esc(obs.amendment_reason || obs.retraction_reason || "—")}</span>
            </div>
          </div>
          ${hist.length > 2 ? `<div class="obs-hint" style="margin-top:6px;">Intermediate revisions: ${hist.slice(1, -1).map((h) => `Rev ${esc(h.revision_n)} (${esc(h.amendment_reason || "updated")})`).join(" · ")}</div>` : ""}
        </details>`
      : "";
    return `
      <div class="obs-item is-amber${obs.retracted ? " is-retracted" : ""}" data-obs-id="${esc(obs.id)}">
        <div class="obs-item-top">
          <div class="obs-item-badges">
            <span class="obs-badge is-amber">${esc(CATEGORY_LABEL[obs.category] || obs.category)}</span>
            ${contextBadge}
            <span class="obs-badge is-slate">${esc(REVIEW_STATE_LABEL[obs.review_state] || obs.review_state)}</span>
            ${obs.retracted ? `<span class="obs-badge is-bad">Retracted</span>` : ""}
          </div>
          <div style="display:flex;gap:6px;flex-wrap:wrap;">
            <button type="button" class="obs-btn-neutral obs-btn-sm" data-obs-amend="${esc(obs.id)}">Amend</button>
            <button type="button" class="obs-btn-neutral obs-btn-sm" data-obs-review="${esc(obs.id)}">Review</button>
          </div>
        </div>
        <div style="font-size:12.5px;line-height:1.45;">${esc(obs.description || "(no description)")}</div>
        <div class="obs-item-meta">
          <span><strong>Source:</strong> ${esc(SOURCE_LABEL[obs.event_source] || obs.event_source)}</span>
          <span><strong>Recorder:</strong> ${esc(obs.recorder_name || obs.recorder_type || "practitioner")} (${esc(obs.recorder_type || "practitioner")})</span>
          <span class="obs-mono"><strong>Observed:</strong> ${esc(formatObservedWithOffset(obs.observed_at_utc, obs.observed_tz_offset))}</span>
          ${obs.occurred_start_utc || obs.occurred_end_utc ? `<span class="obs-mono"><strong>Bounds:</strong> [${esc(obs.occurred_start_utc || "?")}, ${esc(obs.occurred_end_utc || "?")}]</span>` : ""}
        </div>
        ${histHtml}
      </div>`;
  };

  const renderDiffCard = (diff, diffIdx, did) => {
    const affected = Array.isArray(diff.potentially_affected_actions) ? diff.potentially_affected_actions : [];
    const interFails = Array.isArray(diff.intermediate_failures) ? diff.intermediate_failures : [];
    const targetKey = `${did}:${diff.target_identifier || ""}:${diff.field || ""}:${diff.interval_start_utc || ""}:${diff.interval_end_utc || ""}`;
    return `
      <div class="obs-item is-diff" data-obs-diff-idx="${diffIdx}">
        <div class="obs-item-top">
          <div class="obs-item-badges">
            <span class="obs-badge is-bad">${esc(diff.target_identifier || "OS")} · ${esc(diff.field || "value")}</span>
            <span class="obs-badge is-slate">Observed difference only — no automatic update claimed</span>
          </div>
          <button type="button" class="obs-btn-neutral obs-btn-sm" data-obs-review-diff="${esc(targetKey)}">Record review decision</button>
        </div>
        <div class="obs-mono" style="font-size:12.5px;">
          <strong>${esc(diff.before_value || "(empty)")}</strong> → <strong>${esc(diff.after_value || "(empty)")}</strong>
        </div>
        <div class="obs-item-meta obs-mono">
          <span>Interval: [${esc(diff.interval_start_utc || "?")}, ${esc(diff.interval_end_utc || "?")}]</span>
          <span>Method: ${esc(diff.collection_method || "unknown")}</span>
          ${interFails.length ? `<span>Intermediate failures: ${interFails.length}</span>` : ""}
        </div>
        ${interFails.length ? `<div class="obs-hint">Intermediate non-observed readings: ${interFails.map((f) => `${esc(f.status)} (${esc(f.detail_code || f.observed_at_utc || "")})`).join(", ")}</div>` : ""}
        ${affected.length ? `
          <div style="display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin-top:2px;">
            <span class="obs-hint"><strong>Potentially affected actions:</strong></span>
            ${affected.map((a) => `<button type="button" class="obs-action-link" data-obs-jump-entry="${esc(a.entry_id || "")}" data-obs-jump-run="${esc(a.scenario_run_id || a.run_id || "")}">${esc(a.action_id || a.entry_id || "action")}</button>`).join("")}
          </div>
        ` : `<div class="obs-hint">No overlapping journal actions inside this bounded interval.</div>`}
      </div>`;
  };

  const renderWarningOrGap = (item, kind) => {
    if (kind === "warning") {
      return `
        <div class="obs-item">
          <div class="obs-item-badges">
            <span class="obs-badge is-slate">${esc(item.status || "unavailable")}</span>
            <span class="obs-mono" style="font-size:11.5px;">${esc(item.target_identifier || "OS")} · ${esc(item.field || "")}</span>
            ${item.detail_code ? `<span class="obs-hint obs-mono">${esc(item.detail_code)}</span>` : ""}
          </div>
          <div class="obs-hint">${esc(item.error_summary || "Reading was not observed; no removal or change is inferred.")} · ${esc(item.observed_at_utc || "")}</div>
        </div>`;
    }
    return `
      <div class="obs-item">
        <div class="obs-item-badges">
          <span class="obs-badge is-slate">${esc(item.reason || "discrete_checkpoint_gap")}</span>
          <span class="obs-mono" style="font-size:11.5px;">${esc(item.target_identifier || "OS")} · ${esc(item.field || "")}</span>
          ${item.values_equal ? `<span class="obs-badge is-slate">Equal endpoints</span>` : ""}
        </div>
        <div class="obs-hint obs-mono">[${esc(item.interval_start_utc || "?")}, ${esc(item.interval_end_utc || "?")}] · Equal endpoints do not prove uninterrupted stability.</div>
      </div>`;
  };

  const renderReviewCard = (rev) => `
    <div class="obs-item" data-obs-review-id="${esc(rev.id)}">
      <div class="obs-item-top">
        <div class="obs-item-badges">
          <span class="obs-badge is-accent">${esc(DISPOSITION_LABEL[rev.disposition] || rev.disposition)}</span>
          <span class="obs-badge is-slate">${esc(rev.target_kind)} · Rev ${esc(rev.revision_n || 1)}</span>
        </div>
        <span class="obs-hint obs-mono">${esc(rev.reviewed_at_utc || "")} · ${esc(rev.reviewer || "practitioner")}</span>
      </div>
      <div class="obs-compare-grid">
        <div class="obs-compare-col">
          <strong>Original snapshot</strong><br>
          ${esc(snapshotSummaryText(rev.original_snapshot))}
        </div>
        <div class="obs-compare-col">
          <strong>Disposition &amp; rationale</strong><br>
          ${esc(DISPOSITION_LABEL[rev.disposition] || rev.disposition)} — ${esc(rev.rationale || "(no rationale)")}
          ${Array.isArray(rev.affected_action_ids) && rev.affected_action_ids.length ? `<br><span class="obs-hint obs-mono">Affected: ${esc(rev.affected_action_ids.join(", "))}</span>` : ""}
        </div>
      </div>
    </div>`;

  const obsMap = new Map(obsList.map((o) => [o.id, o]));
  const diffMap = new Map();

  const deviceSectionsHtml = sortedDevIds.map((did) => {
    const dObs = obsByDev.get(did) || [];
    const dRev = revByDev.get(did) || [];
    const dAn = analyses.get(did) || {};
    const diffs = Array.isArray(dAn.differences) ? dAn.differences : [];
    const warns = Array.isArray(dAn.coverage_warnings) ? dAn.coverage_warnings : [];
    const gaps = Array.isArray(dAn.gaps) ? dAn.gaps : [];
    const label = devNameById.get(did) || dObs[0]?.device_label || did;
    const isOpen = sortedDevIds.length === 1 || dObs.length > 0 || diffs.length > 0;
    diffs.forEach((df) => {
      const key = `${did}:${df.target_identifier || ""}:${df.field || ""}:${df.interval_start_utc || ""}:${df.interval_end_utc || ""}`;
      diffMap.set(key, df);
    });
    return `
      <details class="obs-dev-card"${isOpen ? " open" : ""}>
        <summary>
          <span>${esc(label)}</span>
          <span class="obs-item-badges">
            <span class="obs-badge is-amber">${dObs.length} observation${dObs.length === 1 ? "" : "s"}</span>
            ${diffs.length ? `<span class="obs-badge is-bad">${diffs.length} diff${diffs.length === 1 ? "" : "s"}</span>` : ""}
            ${(warns.length + gaps.length) ? `<span class="obs-badge is-slate">${warns.length + gaps.length} unavailable/gap</span>` : ""}
            ${dRev.length ? `<span class="obs-badge is-accent">${dRev.length} review${dRev.length === 1 ? "" : "s"}</span>` : ""}
          </span>
        </summary>
        <div class="obs-dev-body">
          <section class="obs-sec">
            <div class="obs-sec-head">
              <h4>Recorded observations (${dObs.length})</h4>
            </div>
            ${dObs.length ? dObs.map(renderObservationCard).join("") : `<div class="obs-hint">No external observations recorded for this device.</div>`}
          </section>
          <section class="obs-sec">
            <div class="obs-sec-head">
              <h4>Version differences &amp; potentially affected actions (${diffs.length})</h4>
            </div>
            ${diffs.length ? diffs.map((df, i) => renderDiffCard(df, i, did)).join("") : `<div class="obs-hint">No observed version differences across comparable checkpoints.</div>`}
          </section>
          <section class="obs-sec">
            <div class="obs-sec-head">
              <h4>Unavailable checks &amp; unobserved gaps (${warns.length + gaps.length})</h4>
              <span class="obs-hint">Equal endpoints do not prove uninterrupted stability.</span>
            </div>
            ${(warns.length || gaps.length)
              ? warns.map((w) => renderWarningOrGap(w, "warning")).join("") + gaps.map((g) => renderWarningOrGap(g, "gap")).join("")
              : `<div class="obs-hint">No unavailable checks or unobserved gaps recorded.</div>`}
          </section>
          <section class="obs-sec">
            <div class="obs-sec-head">
              <h4>Practitioner review decisions (${dRev.length})</h4>
            </div>
            ${dRev.length ? dRev.map(renderReviewCard).join("") : `<div class="obs-hint">No practitioner reviews recorded yet.</div>`}
          </section>
        </div>
      </details>`;
  }).join("");

  const emptyStateHtml = !hasAnyRows
    ? `<div class="obs-empty">
        ${checkpointsEnabled
          ? "No external observations or environment checkpoints have been recorded yet. Use <strong>Record observation</strong> to log out-of-scenario device events without changing scenario counts."
          : `Observer checkpoint collection is off (default). Enable it in <strong>Settings &gt; General</strong> to capture read-only checkpoints around runs.${onOpenSettings ? ` <button type="button" class="obs-btn-neutral obs-btn-sm" data-obs-open-settings style="margin-left:6px;">Open Settings</button>` : ""}`}
      </div>`
    : "";

  const collectDisabled = !liveAllowed || !collectDeviceDefault;
  const collectTooltip = !liveAllowed
    ? "Live checkpoint collection is disabled in Demo mode."
    : (!collectDeviceDefault ? "Select or register a device first." : "Run a targeted read-only checkpoint check.");

  const ledgerValid = statusData?.ledger_verification?.valid;
  const ledgerBadge = statusData?.ledger_verification?.present
    ? (ledgerValid
      ? `<span class="obs-badge is-good">Observer ledger valid</span>`
      : `<span class="obs-badge is-bad">Observer ledger error</span>`)
    : "";

  container.innerHTML = `
    <div class="obs-env-root" data-obs-env-panel="1">
      <div class="obs-env-toolbar">
        <div class="obs-env-toolbar-left">
          <button type="button" class="obs-btn-outline" data-obs-env-record>Record observation</button>
          <span class="obs-badge ${checkpointsEnabled ? "is-good" : "is-slate"}">Checkpoints: ${checkpointsEnabled ? "On" : "Off"}</span>
          ${ledgerBadge}
        </div>
        <div class="obs-env-toolbar-right">
          ${deviceList.length > 1 && !devFilterClean ? `
            <select class="obs-env-select" id="obs-env-collect-device" aria-label="Device for checkpoint check">
              ${buildDeviceOptions(deviceList, collectDeviceDefault)}
            </select>
          ` : ""}
          <select class="obs-env-select" id="obs-env-collect-kind" aria-label="Checkpoint kind"${collectDisabled ? " disabled" : ""}>
            <option value="explicit_refresh">Explicit refresh</option>
            <option value="pre_acquisition">Pre-acquisition</option>
          </select>
          <button type="button" class="obs-btn-neutral" data-obs-env-collect${collectDisabled ? " disabled" : ""} title="${esc(collectTooltip)}">Run checkpoint check</button>
          <button type="button" class="obs-btn-neutral" data-obs-env-export>Export environment package</button>
        </div>
      </div>
      ${loadError ? `<div class="obs-callout is-err" role="alert">${esc(loadError)}</div>` : ""}
      <div id="obs-env-status-msg" class="obs-hint" role="status" aria-live="polite"></div>
      ${!liveAllowed ? `<div class="obs-callout is-slate">Demo mode: live checkpoint collection is unavailable. You can still review historical records, export companion packages, and log offline external observations.</div>` : ""}
      ${summaryCardsHtml ? `<div class="obs-summary-strip">${summaryCardsHtml}</div>` : ""}
      ${emptyStateHtml}
      ${deviceSectionsHtml}
    </div>
  `;

  const reload = () => renderEnvironmentTab(container, {
    deviceFilter: devFilterClean,
    scenarioRunIdFilter: srunFilterClean,
    devices: deviceList,
    token,
    onJumpToEntry,
    onOpenSettings,
  });
  const setStatus = (msg) => {
    const el = container.querySelector("#obs-env-status-msg");
    if (el) el.textContent = msg;
  };

  container.querySelector("[data-obs-env-record]")?.addEventListener("click", () => {
    const pickedDev = container.querySelector("#obs-env-collect-device")?.value || collectDeviceDefault;
    openRecordObservationModal({
      deviceId: pickedDev,
      deviceAlias: devNameById.get(pickedDev) || "",
      scenarioRunId: srunFilterClean,
      devices: deviceList,
      token,
      onSaved: reload,
    });
  });

  container.querySelector("[data-obs-open-settings]")?.addEventListener("click", () => {
    if (typeof onOpenSettings === "function") onOpenSettings();
  });

  container.querySelector("[data-obs-env-collect]")?.addEventListener("click", async (ev) => {
    const btn = ev.currentTarget;
    const devId = container.querySelector("#obs-env-collect-device")?.value || collectDeviceDefault;
    const kind = container.querySelector("#obs-env-collect-kind")?.value || "explicit_refresh";
    if (!devId) return;
    btn.disabled = true;
    setStatus("Collecting read-only environment checkpoint…");
    try {
      const res = await observerFetchJson("/api/observer/checkpoints/collect", {
        method: "POST",
        token,
        body: {
          device_id: devId,
          checkpoint_kind: kind,
          scenario_run_id: srunFilterClean,
        },
      });
      setStatus(`Checkpoint ${res.checkpoint_group_id || ""} recorded (${(res.readings || []).length} reading(s)).`);
      await reload();
    } catch (err) {
      setStatus(err?.message || "Checkpoint collection failed.");
      btn.disabled = false;
    }
  });

  container.querySelector("[data-obs-env-export]")?.addEventListener("click", async (ev) => {
    const btn = ev.currentTarget;
    btn.disabled = true;
    setStatus("Building environment companion package…");
    try {
      const fname = await downloadObserverExport({
        deviceId: devFilterClean,
        scenarioRunId: srunFilterClean,
        token,
      });
      setStatus(`Downloaded ${fname}.`);
    } catch (err) {
      setStatus(err?.message || "Environment export failed.");
    } finally {
      btn.disabled = false;
    }
  });

  container.querySelectorAll("[data-obs-amend]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const obs = obsMap.get(btn.dataset.obsAmend);
      if (obs) openAmendObservationModal(obs, { token, onSaved: reload });
    });
  });

  container.querySelectorAll("[data-obs-review]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const obs = obsMap.get(btn.dataset.obsReview);
      if (!obs) return;
      openRecordReviewModal({
        targetKind: "observation",
        targetId: obs.root_observation_id || obs.id,
        targetRevisionId: obs.id,
        deviceId: obs.device_id,
        deviceEpochId: obs.device_epoch_id,
        scenarioRunId: obs.scenario_run_id,
        originalSnapshot: obs,
        token,
        onSaved: reload,
      });
    });
  });

  container.querySelectorAll("[data-obs-review-diff]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const key = btn.dataset.obsReviewDiff;
      const diff = diffMap.get(key);
      if (!diff) return;
      const actionIds = (diff.potentially_affected_actions || []).map((a) => a.entry_id).filter(Boolean);
      openRecordReviewModal({
        targetKind: "checkpoint_change",
        targetId: `${diff.target_identifier || "os"}:${diff.field || "value"}:${diff.after_checkpoint_group_id || diff.interval_end_utc || ""}`,
        deviceId: diff.device_id,
        deviceEpochId: diff.device_epoch_id,
        originalSnapshot: diff,
        affectedActionIds: actionIds,
        token,
        onSaved: reload,
      });
    });
  });

  container.querySelectorAll("[data-obs-jump-entry]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const entryId = btn.dataset.obsJumpEntry || "";
      const runId = btn.dataset.obsJumpRun || "";
      if (typeof onJumpToEntry === "function") {
        onJumpToEntry({ entryId, scenarioRunId: runId, runId });
      }
    });
  });
}
