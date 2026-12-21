/**
 * PUMA Canvas × OpenVAL Journal — Quick Record Bar & TSV Export Helper
 * Pure ESM module with zero side effects on import.
 */

import { neutralizeFormulaCell } from "./batch-bar.js";

export const QUICK_RECORD_PREFS_KEY = "puma.journal.quickRecord.v1";

export const QUICK_ACTIVITY_CHIPS = [
  "Sent message",
  "Received message",
  "Took photo",
  "Deleted item",
  "Opened app",
  "Changed setting",
];

function defaultEsc(v) {
  return String(v ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function asArray(val) {
  return Array.isArray(val) ? val : [];
}

/**
 * Load remembered phone, application, and session defaults from localStorage safely.
 */
export function loadQuickRecordPrefs() {
  try {
    const raw = globalThis.localStorage?.getItem(QUICK_RECORD_PREFS_KEY);
    if (!raw) return { device_id: "", app_name: "", session_id: "" };
    const parsed = JSON.parse(raw);
    if (!parsed || typeof parsed !== "object") return { device_id: "", app_name: "", session_id: "" };
    return {
      device_id: String(parsed.device_id || "").trim(),
      app_name: String(parsed.app_name || "").trim(),
      session_id: String(parsed.session_id || "").trim(),
    };
  } catch {
    return { device_id: "", app_name: "", session_id: "" };
  }
}

/**
 * Persist remembered phone, application, and session defaults into localStorage safely.
 */
export function saveQuickRecordPrefs({ device_id = "", app_name = "", session_id = "" } = {}) {
  try {
    globalThis.localStorage?.setItem(
      QUICK_RECORD_PREFS_KEY,
      JSON.stringify({
        device_id: String(device_id || "").trim(),
        app_name: String(app_name || "").trim(),
        session_id: String(session_id || "").trim(),
      }),
    );
  } catch {
    // Ignore storage quota or privacy-mode errors.
  }
}

/**
 * Render the compact inline Quick Record bar directly inside the Journal UI.
 */
export function renderQuickRecordBar({
  esc = defaultEsc,
  el,
  open = false,
  devices = [],
  apps = [],
  sessions = [],
  draft = {},
  busy = false,
  capturing = false,
  error = "",
} = {}) {
  if (!el) return;
  el.hidden = !open;
  if (!open) {
    el.innerHTML = "";
    return;
  }

  const devList = asArray(devices);
  const sessList = asArray(sessions);
  const appNames = [];
  const seenApps = new Set();
  for (const item of asArray(apps)) {
    const name = typeof item === "string" ? item.trim() : String(item?.name || item?.label || item?.id || "").trim();
    const key = name.toLowerCase();
    if (!name || seenApps.has(key)) continue;
    seenApps.add(key);
    appNames.push(name);
  }
  const selectedDevId = String(draft.device_id || "").trim();
  const selectedSessId = String(draft.session_id || "").trim();
  const appVal = String(draft.app_name || "");
  const activityVal = String(draft.activity || "");
  const noteVal = String(draft.note || "");
  const occurredVal = String(draft.occurred_at || "");
  const attachments = asArray(draft.attachments);
  const lastSub = draft.lastSubmitted && typeof draft.lastSubmitted === "object" ? draft.lastSubmitted : null;
  const hasLast = Boolean(lastSub && String(lastSub.activity || "").trim());
  const dupTitle = hasLast
    ? `Copy previous: ${String(lastSub.activity || "").slice(0, 60)}`
    : "Save an entry first to duplicate it";
  const cameraIconSvg = `<svg width="13" height="13" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M2 5.5A1.5 1.5 0 0 1 3.5 4h1.6L6.2 2.5h3.6L10.9 4h1.6A1.5 1.5 0 0 1 14 5.5v6A1.5 1.5 0 0 1 12.5 13h-9A1.5 1.5 0 0 1 2 11.5v-6Z"/><circle cx="8" cy="8.5" r="2.25"/></svg>`;

  el.innerHTML = `
    <form class="ov-qr-form" id="ov-qr-form" autocomplete="off" aria-busy="${busy ? "true" : "false"}">
      <div class="ov-qr-top">
        <span class="ov-qr-title">Quick record</span>
        <div class="ov-qr-chips" role="group" aria-label="Frequent activity presets">
          ${QUICK_ACTIVITY_CHIPS.map((label) => {
            const active = activityVal.trim().toLowerCase() === label.toLowerCase();
            return `<button type="button" class="ov-qr-chip${active ? " is-active" : ""}" data-ov-qr-chip="${esc(label)}"${busy ? " disabled" : ""}>${esc(label)}</button>`;
          }).join("")}
        </div>
        <div class="ov-qr-top-actions">
          <button type="button" class="ov-btn ov-btn-xs ov-qr-dup-btn" id="ov-qr-dup" data-ov-qr-dup="1" title="${esc(dupTitle)}"${(!hasLast || busy) ? " disabled" : ""}>Duplicate previous</button>
          <button type="button" class="ov-btn ov-btn-xs" data-ov-action="open-manual" title="Open full manual entry form with file uploads">Full form…</button>
          <button type="button" class="ov-btn ov-btn-ghost ov-btn-xs" data-ov-action="toggle-quick-record" aria-label="Hide quick record bar">Hide</button>
        </div>
      </div>

      <div class="ov-qr-row">
        <select class="ov-select ov-qr-field-sess" id="ov-qr-session" name="session_id" aria-label="Dataset or session" title="Assign new manual entries to a dataset / recording session, or leave unassigned"${busy ? " disabled" : ""}>
          <option value=""${selectedSessId === "" ? " selected" : ""}>Dataset: Unassigned</option>
          ${sessList.map((s) => {
            const sid = String(s?.id || "").trim();
            if (!sid) return "";
            const sname = String(s?.name || sid);
            const liveTag = s?.status === "recording" ? " · Live" : "";
            return `<option value="${esc(sid)}"${sid === selectedSessId ? " selected" : ""}>${esc(sname + liveTag)}</option>`;
          }).join("")}
        </select>

        <select class="ov-select ov-qr-field-dev" id="ov-qr-device" name="device_id" aria-label="Phone"${busy ? " disabled" : ""}>
          <option value="">Phone…</option>
          ${devList.map((d) => {
            const did = String(d?.id || "");
            const lbl = String(d?.display_label || d?.alias || d?.label || did);
            return `<option value="${esc(did)}"${did === selectedDevId ? " selected" : ""}>${esc(lbl)}</option>`;
          }).join("")}
        </select>

        <input class="ov-input ov-qr-field-app" id="ov-qr-app" name="app_name" type="text" list="ov-qr-app-list" value="${esc(appVal)}" placeholder="Application…" aria-label="Application"${busy ? " disabled" : ""}>
        <datalist id="ov-qr-app-list">
          ${appNames.map((n) => `<option value="${esc(n)}"></option>`).join("")}
        </datalist>

        <input class="ov-input ov-qr-field-act" id="ov-qr-activity" name="activity" type="text" maxlength="400" value="${esc(activityVal)}" placeholder="Activity description… (Enter to save)" aria-label="Activity description" required${busy ? " disabled" : ""}>

        <input class="ov-input ov-qr-field-note" id="ov-qr-note" name="note" type="text" maxlength="4000" value="${esc(noteVal)}" placeholder="Notes (optional)" aria-label="Notes (optional)"${busy ? " disabled" : ""}>

        <input class="ov-input ov-qr-field-ts" id="ov-qr-occurred" name="occurred_at" type="datetime-local" value="${esc(occurredVal)}" title="Optional retrospective Occurred at timestamp (Recorded at stays current UTC)" aria-label="Occurred at (optional retrospective timestamp)"${busy ? " disabled" : ""}>

        <button type="button" class="ov-btn ov-qr-capture-btn" id="ov-qr-capture" data-ov-qr-capture="1" title="Capture a live screenshot from the selected phone via ADB"${(!selectedDevId || capturing || busy) ? " disabled" : ""}>${cameraIconSvg}<span>${capturing ? "Capturing…" : "Capture phone screenshot"}</span></button>

        <button type="submit" class="ov-btn ov-btn-primary ov-qr-save-btn" id="ov-qr-save"${busy ? " disabled" : ""}>${busy ? "Saving…" : "Save"}</button>
      </div>

      ${(attachments.length || occurredVal || error) ? `
        <div class="ov-qr-meta">
          ${occurredVal ? `<span class="ov-pill is-warn" title="Occurred at and Recorded at will be stored separately">Retrospective timestamp</span>` : ""}
          ${attachments.map((att, idx) => {
            const fname = String(att?.filename || att?.label || "screenshot.png");
            const shaShort = att?.sha256 ? String(att.sha256).slice(0, 10) : "";
            return `<span class="ov-attach-chip" title="SHA-256: ${esc(att?.sha256 || "")}">${esc(fname)}${shaShort ? ` · ${esc(shaShort)}` : ""} <button type="button" class="ov-qr-chip-x" data-ov-qr-remove-att="${idx}" aria-label="Remove ${esc(fname)}">×</button></span>`;
          }).join("")}
          ${error ? `<span class="ov-qr-error" role="alert">${esc(error)}</span>` : ""}
        </div>
      ` : ""}
    </form>
  `;
}

function cleanTsvCell(value) {
  return String(value ?? "")
    .replace(/\r\n|\r|\n|\t/g, " ")
    .replace(/ {2,}/g, " ")
    .trim();
}

const DEFAULT_TSV_LABELS = {
  id: "ID",
  ts: "Date & time",
  timestamp: "Date & time",
  device: "Phone",
  phone: "Phone",
  app: "App",
  activity: "Activity",
  state: "Execution",
  execution: "Execution",
  relations: "Linked",
  evidence: "Evidence",
  review: "Status",
  verdict: "Status",
  notes: "Notes",
};

/**
 * Format rows as clean TSV matching visible columns (excluding checkbox column).
 */
export function formatRowsAsTsv(rows = [], cols = [], helpers = {}) {
  const rowList = asArray(rows);
  const dataCols = asArray(cols).filter((c) => c && c.id && c.id !== "chk");
  if (!rowList.length || !dataCols.length) return "";

  const displayIdFn = typeof helpers.displayId === "function"
    ? helpers.displayId
    : (e) => {
      const n = Number(e?.seq);
      return Number.isFinite(n) && n > 0 ? `JRN-${String(Math.trunc(n)).padStart(4, "0")}` : String(e?.id || "");
    };
  const formatTsFn = typeof helpers.formatTs === "function"
    ? helpers.formatTs
    : (raw) => String(raw || "");
  const effActivityFn = typeof helpers.activity === "function"
    ? helpers.activity
    : (e) => String(e?.effective_action_label || e?.effective_intended_activity || e?.action_label || e?.intended_activity || "");
  const effOutcomeFn = typeof helpers.outcome === "function"
    ? helpers.outcome
    : (e) => String(e?.effective_practitioner_outcome || e?.practitioner_outcome || "unreviewed");
  const effNoteFn = typeof helpers.note === "function"
    ? helpers.note
    : (e) => String(e?.effective_note ?? e?.practitioner_note ?? "");
  const stateLabelFn = typeof helpers.stateLabel === "function"
    ? helpers.stateLabel
    : (e) => String(e?.run_outcome || "");

  const headerLine = dataCols
    .map((c) => neutralizeFormulaCell(cleanTsvCell(DEFAULT_TSV_LABELS[c.id] || c.label || c.id), { stripControlWhitespace: true }))
    .join("\t");

  const lines = [headerLine];
  for (const entry of rowList) {
    const vals = dataCols.map((col) => {
      switch (col.id) {
        case "id":
          return displayIdFn(entry);
        case "ts":
        case "timestamp":
          return formatTsFn(entry?.started_at || entry?.recorded_at || "");
        case "phone":
        case "device":
          return entry?.device_display_label || entry?.device_label || entry?.device_id || "";
        case "app":
          return entry?.app_name || entry?.app_id || "";
        case "activity":
          return effActivityFn(entry);
        case "state":
        case "execution":
          return stateLabelFn(entry);
        case "relations": {
          const rels = asArray(entry?.derived_relations);
          return rels.map((r) => `${r?.relation_type || "linked"} ${r?.peer_entry_id || ""}`.trim()).join("; ");
        }
        case "evidence": {
          const refs = asArray(entry?.evidence_refs);
          return refs.map((r) => String(r?.filename || r?.label || r?.path || r?.kind || "artefact").split(/[\\/]/).pop()).join("; ");
        }
        case "review":
        case "verdict":
          return effOutcomeFn(entry);
        case "notes":
          return effNoteFn(entry);
        default:
          return "";
      }
    });
    lines.push(vals.map((v) => neutralizeFormulaCell(cleanTsvCell(v), { stripControlWhitespace: true })).join("\t"));
  }
  return lines.join("\n");
}
